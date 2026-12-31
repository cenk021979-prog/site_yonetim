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


if __name__ == "__main__":
    unittest.main()
