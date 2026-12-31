"""F6 hardening tests: log redaction, SN+IP allowlist, localhost fallback, CORS allowlist & config masking."""

import asyncio
import json
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import websockets

from config import BridgeConfig
from dashboard import DashboardServer
from log_redact import mask_card, redact_payload, redact_text
from remote_bridge import RemoteCloudBridge
from sc500_ws import SC500WebSocketManager
from storage import BridgeStorage


class TestLogRedaction(unittest.TestCase):
    def test_masks_secrets_cards_pins_and_qr_signatures(self):
        self.assertEqual(mask_card("1234567890"), "****7890")
        self.assertEqual(mask_card("1234"), "****")

        raw = {
            "cmd": "setuserinfo",
            "enrollid": 10,
            "backupnum": 11,
            "record": "3142615691",
            "api_token": "super-secret-token",
            "totp_secret": "deadbeef",
            "pin": "9876",
            "sig": "abcdef123456",
            "card_uid": "04A1B2C3D4",
        }
        red = redact_payload(raw)
        self.assertEqual(red["record"], "****5691")
        self.assertEqual(red["api_token"], "***")
        self.assertEqual(red["totp_secret"], "***")
        self.assertEqual(red["pin"], "***")
        self.assertEqual(red["sig"], "***")
        self.assertEqual(red["card_uid"], "****C3D4")

        qr_txt = redact_text("GQ1|1001|101|59956852|0123456789abcdef Bearer secret123")
        self.assertNotIn("0123456789abcdef", qr_txt)
        self.assertNotIn("secret123", qr_txt)
        self.assertIn("GQ1|1001|101|59956852|***", qr_txt)
        self.assertIn("Bearer ***", qr_txt)

        # Inbound getuserinfo responses also mask PIN/card/photo records
        gi_card = redact_payload({"ret": "getuserinfo", "backupnum": 11, "record": "0004549082"})
        self.assertEqual(gi_card["record"], "****9082")
        gi_pin = redact_payload({"ret": "getuserinfo", "backupnum": 10, "record": "123456"})
        self.assertEqual(gi_pin["record"], "***")
        gi_photo = redact_payload({"ret": "getuserinfo", "backupnum": 50, "record": "base64data"})
        self.assertEqual(gi_photo["record"], "***")


class TestAllowlistAndDashboardHardening(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.storage = BridgeStorage(Path(self.tmpdir.name) / "test_f6.db")
        self.cfg = BridgeConfig(
            ws_host="127.0.0.1",
            ws_port=17888,
            http_host="0.0.0.0",
            http_port=18180,
            local_api_key="",
            cors_allowed_origins="http://allowed.local",
            api_token="1.abcdef0123456789abcdef0123456789abcdef0123456789",
            offline_qr_secret="super-secret-qr",
            allowed_devices=[{"sn": "SC500D-OK", "ip": "127.0.0.1"}],
        )
        self.mgr = SC500WebSocketManager(self.cfg, self.storage)
        self.remote = RemoteCloudBridge(self.cfg, self.storage, self.mgr)
        self.dash = DashboardServer(self.cfg, self.storage, self.mgr, self.remote)
        await self.mgr.start()
        self.dash.start()

    async def asyncTearDown(self):
        self.dash.stop()
        await self.remote.stop()
        await self.mgr.stop()
        self.storage.close()
        self.tmpdir.cleanup()

    async def test_allowlist_rejects_unknown_device_and_accepts_listed(self):
        # Unknown SN rejected with result=False and code 4003
        async with websockets.connect("ws://127.0.0.1:17888/pub/chat") as ws:
            await ws.send(json.dumps({"cmd": "reg", "sn": "SC500D-ROGUE", "devinfo": {}}))
            reply = json.loads(await ws.recv())
            self.assertFalse(reply["result"])
            with self.assertRaises(websockets.exceptions.ConnectionClosed) as ctx:
                await ws.recv()
            self.assertEqual(ctx.exception.code, 4003)

        events = self.storage.recent_events(10, kind="security_rejected")
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["sn"], "SC500D-ROGUE")

        # Listed SN+IP accepted
        self.assertTrue(self.mgr.is_device_allowed("SC500D-OK", "127.0.0.1:50000"))
        self.assertFalse(self.mgr.is_device_allowed("SC500D-OK", "192.168.1.99:50000"))

    def test_localhost_binding_cors_masking_and_warnings(self):
        # Empty local_api_key forces bind to 127.0.0.1 even when config asks for 0.0.0.0
        self.assertEqual(self.dash._httpd.server_address[0], "127.0.0.1")

        base = "http://127.0.0.1:18180"

        # Allowed CORS origin reflected
        req_ok = urllib.request.Request(f"{base}/api/health", headers={"Origin": "http://allowed.local"})
        with urllib.request.urlopen(req_ok, timeout=5) as r:
            self.assertEqual(r.headers.get("Access-Control-Allow-Origin"), "http://allowed.local")

        # Disallowed CORS origin omitted
        req_bad = urllib.request.Request(f"{base}/api/health", headers={"Origin": "http://evil.example"})
        with urllib.request.urlopen(req_bad, timeout=5) as r:
            self.assertIsNone(r.headers.get("Access-Control-Allow-Origin"))

        # /api/bridge/config masks api_token & offline_qr_secret
        with urllib.request.urlopen(f"{base}/api/bridge/config", timeout=5) as r:
            cfg_body = json.loads(r.read().decode("utf-8"))
        self.assertNotIn("api_token", cfg_body["config"])
        self.assertNotIn("offline_qr_secret", cfg_body["config"])
        self.assertTrue(cfg_body["config"]["has_api_token"])
        self.assertTrue(cfg_body["config"]["api_token_masked"].startswith("***"))

        # /api/state exposes security_warnings when local_api_key empty
        with urllib.request.urlopen(f"{base}/api/state", timeout=5) as r:
            state = json.loads(r.read().decode("utf-8"))
        self.assertTrue(any("local_api_key" in w for w in state["security_warnings"]))
        self.assertFalse(state["allow_all_qr"])

        # Secrets masked on /api/users, /api/devices, and /api/state
        self.storage.upsert_user(
            enrollid=77,
            name="Mask Test",
            card_no="0004549082",
            pin="135790",
            totp_secret="deadbeef01020304",
        )
        self.storage.upsert_device("SC500D-OK", "127.0.0.1", 1)
        self.storage.update_device_bridge_binding("SC500D-OK", "SC500D_OK", "super-master-door-token", 1)
        with urllib.request.urlopen(f"{base}/api/state", timeout=5) as r:
            state2 = json.loads(r.read().decode("utf-8"))
        u77 = [u for u in state2["users"] if u["enrollid"] == 77][0]
        self.assertNotIn("totp_secret", u77)
        self.assertNotIn("pin", u77)
        self.assertTrue(u77["has_totp_secret"])
        self.assertTrue(u77["has_pin"])
        self.assertEqual(u77["card_no"], "****9082")
        d0 = [d for d in state2["devices"] if d["sn"] == "SC500D-OK"][0]
        self.assertNotIn("local_control_token", d0)
        self.assertTrue(d0["has_local_token"])

        # REMOTE_MANAGED blocks destructive endpoints when remote_enabled=True
        self.cfg.remote_enabled = True
        try:
            for path, body in (
                ("/api/command", {"sn": "SC500D-OK", "payload": {"cmd": "cleanuser"}}),
                ("/api/device/maintenance", {"sn": "SC500D-OK", "action": "initsys"}),
                ("/api/users/clean_inactive", {}),
                ("/api/qrcodes", {"code": "BACKDOOR"}),
                ("/api/settings", {"allow_all_qr": True}),
            ):
                req = urllib.request.Request(
                    f"{base}{path}",
                    data=json.dumps(body).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(req, timeout=5)
                self.assertEqual(ctx.exception.code, 403, f"expected 403 for {path}")
                err_body = json.loads(ctx.exception.read().decode("utf-8"))
                self.assertEqual(err_body.get("code"), "REMOTE_MANAGED")
        finally:
            self.cfg.remote_enabled = False

    async def test_unregistered_ws_frame_rejected_before_reg(self):
        async with websockets.connect("ws://127.0.0.1:17888/pub/chat") as ws:
            await ws.send(json.dumps({"cmd": "sendlog", "sn": "SC500D-OK", "record": []}))
            with self.assertRaises(websockets.exceptions.ConnectionClosed) as ctx:
                await ws.recv()
            self.assertEqual(ctx.exception.code, 4003)

    async def test_paket2_timezone_device_token_clear_and_qr_warning(self):
        from datetime import datetime, timezone
        from remote_bridge import _to_iso_or_none, _utc_iso_to_local_str

        iso_local = _to_iso_or_none("2026-12-31 12:00:00")
        self.assertIsNotNone(iso_local)
        dt_parsed = datetime.fromisoformat(iso_local)
        self.assertIsNotNone(dt_parsed.tzinfo)

        utc_str = "2026-12-31T09:00:00Z"
        expected_local = datetime(2026, 12, 31, 9, 0, 0, tzinfo=timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S")
        self.assertEqual(_utc_iso_to_local_str(utc_str, "fallback"), expected_local)

        # Device warning surfaces in DashboardServer._security_warnings()
        self.mgr.device_warnings["SC500D-OK"] = ["SC500D-OK: use_qrcode=2 (uyari)"]
        try:
            warns = self.dash._security_warnings()
            self.assertTrue(any("use_qrcode=2" in w for w in warns))
        finally:
            self.mgr.device_warnings.clear()

        # Stale local_control_token cleared when device omitted or inactive in credentials/sync
        self.storage.upsert_device("SC500D-STALE", "127.0.0.1", 0)
        self.storage.update_device_bridge_binding("SC500D-STALE", "SC500D_STALE", "old-token", 99)
        self.assertEqual(self.storage.get_device("SC500D-STALE")["local_control_token"], "old-token")

        fake_remote = RemoteCloudBridge(self.cfg, self.storage, self.mgr)
        def _fake_http(method, endpoint, body=None, timeout=15):
            return {
                "ok": True,
                "cursor": "1",
                "enrollments": [],
                "cards": [],
                "devices": [],
                "revoked_users": [],
            }
        fake_remote._http_request = _fake_http
        await fake_remote.pull_credentials_once()
        self.assertEqual(self.storage.get_device("SC500D-STALE")["local_control_token"], "")

    async def test_paket2_local_ctrl_v3_rejects_expired_user(self):
        from local_ctrl_v2 import LocalCtrlV2Server, compute_local_v3_signature, derive_local_v3_user_key

        self.storage.upsert_device("SC500D-V3", "127.0.0.1", 1)
        self.storage.update_device_bridge_binding("SC500D-V3", "SC500D_V3", "master-v3-tok", 1)
        self.storage.upsert_user(
            enrollid=501,
            name="Suresi Bitmis",
            user_code=50100,
            valid_from="2020-01-01 00:00:00",
            valid_to="2020-01-02 00:00:00",
            enabled=1,
        )
        replies = []
        srv = LocalCtrlV2Server(self.cfg, self.storage, self.mgr, allow_loopback=True)
        srv._send_json = lambda payload, addr: replies.append(payload)
        state = srv._get_state("SC500D_V3")
        uk = derive_local_v3_user_key("master-v3-tok", 50100)
        sig = compute_local_v3_signature(uk, "open", "SC500D_V3", state.ch, 50100)
        pkt = json.dumps({
            "action": "open",
            "v": 3,
            "target_uid": "SC500D_V3",
            "ch": state.ch,
            "u": "50100",
            "sig": sig,
            "nonce": "n1",
        }).encode("utf-8")
        srv.handle_datagram(pkt, ("127.0.0.1", 9999))
        self.assertEqual(len(replies), 1)
        self.assertFalse(replies[0]["ok"])
        self.assertEqual(replies[0]["error"], "unauthorized")

    async def test_paket3_max_uses_placeholder_qr_quarantine_pagination_and_events(self):
        import io
        import time
        import urllib.error
        from qr_auth import generate_gq1_qr, generate_totp_qr, verify_qr

        # B-H6: GQ1 max_uses enforcement
        secret = "00112233445566778899aabbccddeeff00112233"
        self.storage.upsert_user(
            enrollid=601,
            name="Tek Kullanimlik Misafir",
            totp_secret=secret,
            valid_from="2020-01-01 00:00:00",
            valid_to="2099-12-31 23:59:59",
            enabled=1,
            max_uses=1,
        )
        t_now = int(time.time())
        qr1 = generate_gq1_qr(1001, 601, secret, now_ts=t_now)["qr"]
        d1 = verify_qr(qr1, self.storage, "dummy", expected_site_code="1001", now_ts=t_now)
        self.assertEqual(d1.access, 1)
        qr2 = generate_gq1_qr(1001, 601, secret, now_ts=t_now + 60)["qr"]
        d2 = verify_qr(qr2, self.storage, "dummy", expected_site_code="1001", now_ts=t_now + 60)
        self.assertEqual(d2.access, 0)
        self.assertEqual(d2.reason, "user_max_uses")

        # B-M7: placeholder legacy secret rejected even when legacy_shared_qr_enabled=True
        legacy_qr = generate_totp_qr(601, "CHANGE-ME-SHARED-HMAC-SECRET", "GUDE", now_ts=t_now)["qr"]
        dl = verify_qr(
            legacy_qr,
            self.storage,
            "CHANGE-ME-SHARED-HMAC-SECRET",
            "GUDE",
            legacy_shared_qr_enabled=True,
            now_ts=t_now,
        )
        self.assertEqual(dl.access, 0)
        self.assertEqual(dl.reason, "legacy_placeholder_secret")

        # B-M2 & B-M9: _store_punch_record skips mode=0 & mode=13 from sync (synced=-1), maps mode=3 -> card
        self.mgr._store_punch_record("SC500D-OK", {"enrollid": 601, "mode": 0, "time": "2026-12-31 10:00:00"})
        self.mgr._store_punch_record("SC500D-OK", {"enrollid": 601, "mode": 13, "time": "2026-12-31 10:01:00"})
        self.mgr._store_punch_record("SC500D-OK", {"enrollid": 601, "mode": 3, "time": "2026-12-31 10:02:00"})
        evs = self.storage.recent_events(limit=10)
        by_kind = {e["kind"]: e for e in evs}
        self.assertIn("door_event", by_kind)
        self.assertEqual(by_kind["door_event"]["synced"], -1)
        self.assertIn("qr_echo", by_kind)
        self.assertEqual(by_kind["qr_echo"]["synced"], -1)
        self.assertIn("card", by_kind)
        self.assertEqual(by_kind["card"]["synced"], 0)
        # B-M8: chronological ordering by event_time DESC
        times = [e["event_time"] for e in evs[:3] if e["event_time"].startswith("2026-12-31 10:")]
        self.assertEqual(times, sorted(times, reverse=True))

        # B-H2: open_door rejects empty sn without queuing event
        bad_open = await self.mgr.open_door("")
        self.assertFalse(bad_open["ok"])

        # B-H2: poison-pill HTTP 400 quarantine does not block valid event
        bad_inserted, _ = self.storage.record_event(
            sn="BAD-SN", kind="card", detail="bad", event_time="2026-12-31 11:00:00",
            event_uid="poison-1", needs_remote_sync=True,
        )
        self.assertTrue(bad_inserted)
        fake_remote = RemoteCloudBridge(self.cfg, self.storage, self.mgr)
        def _http_quarantine(method, endpoint, body=None, timeout=15):
            if body and any(ev["event_uid"] == "poison-1" for ev in body.get("events", [])):
                raise urllib.error.HTTPError("http://x", 400, "Bad Request", {}, io.BytesIO(b'{"error":"bad"}'))
            return {"ok": True}
        fake_remote._http_request = _http_quarantine
        synced = await fake_remote.push_unsynced_events_once(limit=50)
        self.assertGreaterEqual(synced, 1)
        self.assertEqual(self.storage.count_quarantined_events(), 1)
        self.assertEqual(self.storage.count_unsynced_events(), 0)

        # B-H7: pull_credentials_once follows has_more pagination
        self.storage.set_setting("last_remote_user_cursor", "0")
        pages_called = []
        def _http_pages(method, endpoint, body=None, timeout=15):
            pages_called.append(endpoint)
            if "since=0" in endpoint:
                return {"ok": True, "cursor": "1", "has_more": True, "enrollments": [{"enrollid": 701, "name": "P1", "enabled": True}], "cards": [], "devices": []}
            return {"ok": True, "cursor": "2", "has_more": False, "enrollments": [{"enrollid": 702, "name": "P2", "enabled": True}], "cards": [], "devices": []}
        fake_remote._http_request = _http_pages
        total = await fake_remote.pull_credentials_once()
        self.assertEqual(total, 2)
        self.assertEqual(len(pages_called), 2)
        self.assertIsNotNone(self.storage.get_user_by_id(701))
        self.assertIsNotNone(self.storage.get_user_by_id(702))

    async def test_paket4a1_secret_preservation_csrf_stats_and_device_mask(self):
        from unittest.mock import patch

        base = "http://127.0.0.1:18180"

        def _req(path, payload=None, method="POST", headers=None):
            hdrs = dict(headers or {})
            data = json.dumps(payload).encode("utf-8") if payload is not None else b""
            req = urllib.request.Request(f"{base}{path}", data=data, headers=hdrs, method=method)
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, r.read().decode("utf-8")

        # BRIDGE-C1: blank api_token/offline_qr_secret preserves existing values
        with patch("dashboard.save_config"):
            st, _ = await asyncio.to_thread(
                _req,
                "/api/bridge/config",
                {
                    "api_token": "",
                    "offline_qr_secret": "",
                    "site_code": "1234",
                    "local_ctrl_accept_v2": False,
                },
                "POST",
                {"Content-Type": "application/json"},
            )
            self.assertEqual(st, 200)
        self.assertTrue(self.cfg.api_token.startswith("1.abcdef"))
        self.assertEqual(self.cfg.offline_qr_secret, "super-secret-qr")
        self.assertEqual(self.cfg.site_code, "1234")
        self.assertFalse(self.cfg.local_ctrl_accept_v2)

        # BRIDGE-H1: masked card_no and blank pin preserve existing values unless clear_* set
        self.storage.upsert_user(enrollid=801, name="CardPin", card_no="0004549082", pin="0042")
        st_keep, _ = await asyncio.to_thread(
            _req,
            "/api/users",
            {"enrollid": 801, "name": "CardPin Updated", "card_no": "****9082", "pin": ""},
            "POST",
            {"Content-Type": "application/json"},
        )
        self.assertEqual(st_keep, 200)
        u801 = self.storage.get_user_by_id(801)
        self.assertEqual(u801["card_no"], "0004549082")
        self.assertEqual(u801["pin"], "0042")

        st_clear, _ = await asyncio.to_thread(
            _req,
            "/api/users",
            {"enrollid": 801, "name": "CardPin Cleared", "clear_card": True, "clear_pin": True},
            "POST",
            {"Content-Type": "application/json"},
        )
        self.assertEqual(st_clear, 200)
        u801_c = self.storage.get_user_by_id(801)
        self.assertEqual(u801_c["card_no"], "")
        self.assertEqual(u801_c["pin"], "")

        # BRIDGE-H2: /api/device/users masks card_no and removes pin
        async def _fake_fetch(sn, with_details=True, import_to_local=False):
            return {"ok": True, "count": 1, "users": [{"enrollid": 1, "card_no": "0004549082", "pin": "1234", "name": "A"}]}
        with patch.object(self.mgr, "fetch_device_users", side_effect=_fake_fetch):
            _, body_du = await asyncio.to_thread(_req, "/api/device/users?sn=SC500D-OK", None, "GET", None)
            du = json.loads(body_du)
        self.assertEqual(du["users"][0]["card_no"], "****9082")
        self.assertNotIn("pin", du["users"][0])
        self.assertTrue(du["users"][0]["has_pin"])

        # BRIDGE-H3: foreign Origin blocked with 403, missing Content-Type blocked with 400
        with self.assertRaises(urllib.error.HTTPError) as ctx_orig:
            await asyncio.to_thread(
                _req,
                "/api/settings",
                {"allow_all_qr": False},
                "POST",
                {"Content-Type": "application/json", "Origin": "http://evil.example"},
            )
        self.assertEqual(ctx_orig.exception.code, 403)

        with self.assertRaises(urllib.error.HTTPError) as ctx_ct:
            await asyncio.to_thread(_req, "/api/settings", None, "POST", {})
        self.assertEqual(ctx_ct.exception.code, 400)

        # Stats count card/pin/face kinds
        self.storage.record_event(sn="SC500D-OK", kind="card", detail="c", enrollid=801, event_time="2026-12-31 12:00:00")
        self.storage.record_event(sn="SC500D-OK", kind="pin", detail="p", enrollid=801, event_time="2026-12-31 12:01:00")
        self.storage.record_event(sn="SC500D-OK", kind="face", detail="f", enrollid=801, event_time="2026-12-31 12:02:00")
        stats = self.storage.get_user_access_stats()
        self.assertEqual(stats[801]["count"], 3)
        self.assertEqual(stats[801]["last_at"], "2026-12-31 12:02:00")


if __name__ == "__main__":
    unittest.main()
