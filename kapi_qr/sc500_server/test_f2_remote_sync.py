"""F2 unit & integration tests for SC500D Local Bridge remote sync (no live device needed)."""

import asyncio
import json
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

SERVER_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SERVER_DIR))

from card_format import hex_uid_to_sc500_card_no, normalize_hex_uid, sc500_card_no_to_hex_uid
from config import BridgeConfig, load_config, save_config
from dashboard import DashboardServer
from dpapi_store import DPAPI_PREFIX, is_dpapi_supported, protect_secret, unprotect_secret
from remote_bridge import RemoteCloudBridge
from sc500_ws import SC500WebSocketManager
from storage import BridgeStorage


class FakeSC500Manager:
    """Stub SC500D manager that records sync and open_door calls (no hardware)."""

    def __init__(self, loop: asyncio.AbstractEventLoop):
        self.loop = loop
        self.sessions = {"SC500D R11033": object()}
        self.sync_calls = 0
        self.open_door_calls = []
        self.console = []

    def log_console(self, direction: str, sn: str, payload):
        self.console.append((direction, sn, str(payload)))

    async def sync_all_connected_devices(self):
        self.sync_calls += 1

    async def open_door(self, sn: str, door_num: int = 1, source: str = "remote_bridge", reason: str = ""):
        self.open_door_calls.append((sn, door_num, source, reason))
        return {"ok": True}


class FakeF1Server:
    """Local HTTP fake implementing /bridge/v1/* for F2 verification."""

    def __init__(self):
        self.received_events = []
        self.received_event_ids = set()
        self.return_500_on_events = False
        self.heartbeats = []
        self.command_results = []
        self.pending_commands = []
        self.sync_response = {
            "ok": True,
            "cursor": "12",
            "enrollments": [],
            "cards": [],
            "devices": [],
        }

        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                pass

            def _reply(self, code: int, obj: dict):
                raw = json.dumps(obj).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _read_json(self) -> dict:
                n = int(self.headers.get("Content-Length") or "0")
                return json.loads(self.rfile.read(n).decode("utf-8")) if n else {}

            def do_GET(self):
                parsed = urlparse(self.path)
                if parsed.path == "/health":
                    self._reply(200, {"ok": True})
                    return
                if parsed.path == "/bridge/v1/credentials/sync":
                    self._reply(200, outer.sync_response)
                    return
                if parsed.path == "/bridge/v1/commands/wait":
                    cmds = list(outer.pending_commands)
                    outer.pending_commands.clear()
                    self._reply(200, {"ok": True, "commands": cmds})
                    return
                self._reply(404, {"ok": False})

            def do_POST(self):
                parsed = urlparse(self.path)
                body = self._read_json()
                if parsed.path == "/bridge/v1/claim":
                    self._reply(200, {"ok": True})
                    return
                if parsed.path == "/bridge/v1/heartbeat":
                    outer.heartbeats.append(body)
                    self._reply(200, {"ok": True})
                    return
                if parsed.path == "/bridge/v1/events/batch":
                    if outer.return_500_on_events:
                        self._reply(500, {"ok": False, "error": "simulated outage"})
                        return
                    accepted = 0
                    duplicates = 0
                    for ev in body.get("events", []):
                        uid = ev["event_uid"]
                        if uid in outer.received_event_ids:
                            duplicates += 1
                        else:
                            outer.received_event_ids.add(uid)
                            outer.received_events.append(ev)
                            accepted += 1
                    self._reply(200, {"ok": True, "accepted": accepted, "duplicates": duplicates})
                    return
                if parsed.path.startswith("/bridge/v1/commands/") and parsed.path.endswith("/result"):
                    cmd_id = int(parsed.path.split("/")[4])
                    outer.command_results.append({"id": cmd_id, **body})
                    self._reply(200, {"ok": True})
                    return
                self._reply(404, {"ok": False})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def test_1_dpapi_and_config_migration(tmp: Path):
    secret = "7.0123456789abcdef0123456789abcdef0123456789abcdef"
    enc = protect_secret(secret)
    if is_dpapi_supported():
        assert enc.startswith(DPAPI_PREFIX), "Windows DPAPI should prefix encrypted token"
        assert secret not in enc
    assert unprotect_secret(enc) == secret

    cfg_path = tmp / "config.json"
    cfg_path.write_text(json.dumps({"api_token": secret, "remote_enabled": False}), encoding="utf-8")
    loaded = load_config(cfg_path)
    assert loaded.api_token == secret
    disk_raw = json.loads(cfg_path.read_text(encoding="utf-8"))
    if is_dpapi_supported():
        assert disk_raw["api_token"].startswith(DPAPI_PREFIX)
        assert secret not in disk_raw["api_token"]

    # save_config preserves plaintext in memory while keeping disk encrypted
    save_config(loaded, cfg_path)
    assert loaded.api_token == secret
    print("[PASS] F2 Test 1: DPAPI secret protection & auto-migration")


def test_2_card_format_conversions():
    assert normalize_hex_uid("04:a3 2b-1c") == "04A32B1C"
    assert normalize_hex_uid("ZZ") is None
    assert normalize_hex_uid("123") is None  # odd length

    le = hex_uid_to_sc500_card_no("04A32B1C", "decimal_le")
    be = hex_uid_to_sc500_card_no("04A32B1C", "decimal_be")
    hp = hex_uid_to_sc500_card_no("04A32B1C", "hex_plain")
    wg = hex_uid_to_sc500_card_no("04A32B1C", "wiegand26")

    assert le == "0472621828"
    assert be == "0077802268"
    assert hp == "04A32B1C"
    assert wg == "16311036"
    assert sc500_card_no_to_hex_uid(le, "decimal_le") == "04A32B1C"
    assert sc500_card_no_to_hex_uid(be, "decimal_be") == "04A32B1C"
    assert sc500_card_no_to_hex_uid(hp, "hex_plain") == "04A32B1C"
    assert sc500_card_no_to_hex_uid(wg, "wiegand26") == "00A32B1C"
    print("[PASS] F2 Test 2: card_format HEX <-> SC500D conversions")


async def run_async_tests(tmp: Path):
    loop = asyncio.get_running_loop()
    fake = FakeF1Server()
    storage = BridgeStorage(tmp / "f2.db")
    mgr = FakeSC500Manager(loop)
    cfg = BridgeConfig(
        remote_enabled=True,
        remote_api_base=fake.base_url,
        api_token="1." + "a" * 48,
        db_path=str(tmp / "f2.db"),
        photos_dir=str(tmp / "photos"),
        card_uid_format="decimal_le",
        http_port=18089,
    )
    bridge = RemoteCloudBridge(cfg, storage, mgr)
    try:
        # Test 3: 35-event outage buffer (500 keeps unsynced, recovery sends all 35 oldest-first, 0 dup/loss)
        for i in range(1, 36):
            storage.record_event(
                sn="SC500D R11033",
                kind="card",
                detail=f"Punch #{i}",
                event_time=f"2026-12-31 10:{i:02d}:00",
                enrollid=101,
                access=1,
                event_uid=f"ev-{i:03d}",
            )
        assert storage.count_unsynced_events() == 35

        fake.return_500_on_events = True
        try:
            await bridge.push_unsynced_events_once(limit=20)
            raise AssertionError("Expected HTTP 500 error")
        except urllib.error.HTTPError:
            pass
        assert storage.count_unsynced_events() == 35, "Events must remain unsynced on HTTP 500"

        fake.return_500_on_events = False
        sent1 = await bridge.push_unsynced_events_once(limit=20)
        sent2 = await bridge.push_unsynced_events_once(limit=20)
        assert sent1 == 20 and sent2 == 15
        assert storage.count_unsynced_events() == 0
        assert [e["event_uid"] for e in fake.received_events] == [f"ev-{i:03d}" for i in range(1, 36)]
        assert all(e.get("pc_received_at") for e in fake.received_events)
        print("[PASS] F2 Test 3: 35-event offline buffer, 500 retry safety, oldest-first sync")

        # Test 4: credentials/sync delta (enrollments + access_cards HEX + totp_secret + devices + deleted)
        fake.sync_response = {
            "ok": True,
            "cursor": "42",
            "enrollments": [
                {
                    "enrollid": 101,
                    "person_id": 11,
                    "user_code": 77,
                    "name": "Ahmet Yilmaz",
                    "totp_secret": "00112233445566778899",
                    "enabled": True,
                    "deleted": False,
                },
                {
                    "enrollid": 102,
                    "name": "Eski Sakin",
                    "enabled": False,
                    "deleted": True,
                },
            ],
            "cards": [
                {"card_id": 1, "person_id": 11, "enrollid": 101, "card_uid": "04A32B1C", "active": True},
            ],
            "devices": [
                {
                    "device_sn": "SC500D R11033",
                    "door_id": 5,
                    "local_uid": "SC500D_R11033",
                    "local_control_token": "deadbeef" * 3,
                    "is_active": True,
                }
            ],
        }
        changed = await bridge.pull_credentials_once()
        assert changed >= 2
        assert storage.get_setting("last_remote_user_cursor") == "42"
        u101 = storage.get_user_by_id(101)
        assert u101["card_no"] == "0472621828"
        assert u101["totp_secret"] == "00112233445566778899"
        assert u101["user_code"] == 77
        u102 = storage.get_user_by_id(102)
        assert u102["deleted"] == 1
        dev = storage.get_device("SC500D R11033")
        assert dev["local_uid"] == "SC500D_R11033"
        assert dev["door_id"] == 5
        assert mgr.sync_calls >= 1
        print("[PASS] F2 Test 4: credentials/sync delta + access_cards HEX + device binding")

        # Test 5: Long-polling ping & expired open_door (never fires relay)
        future_exp = (datetime.now(timezone.utc) + timedelta(seconds=10)).isoformat()
        past_exp = (datetime.now(timezone.utc) - timedelta(seconds=5)).isoformat()
        fake.pending_commands = [
            {"id": 1, "action": "ping", "device_sn": None, "payload": {}, "expires_at": future_exp},
            {"id": 2, "action": "open_door", "device_sn": "SC500D R11033", "payload": {"door_num": 1}, "expires_at": past_exp},
        ]
        handled = await bridge.poll_commands_once(timeout_sec=2)
        assert handled == 2
        assert mgr.open_door_calls == [], "Expired open_door must NEVER trigger relay"
        by_id = {r["id"]: r for r in fake.command_results}
        assert by_id[1]["status"] == "done"
        assert by_id[2]["status"] == "failed"
        assert by_id[2]["result"]["code"] == "COMMAND_EXPIRED"
        print("[PASS] F2 Test 5: Long-polling ping & expired open_door safety")

        # Test 6: Heartbeat clock skew + dashboard 403 read-only guard when remote_enabled=True
        dev_time = (datetime.now() + timedelta(seconds=15)).strftime("%Y-%m-%d %H:%M:%S")
        storage.upsert_device("SC500D R11033", "192.168.1.112", 1, {"time": dev_time})
        await bridge.send_heartbeat_once()
        assert len(fake.heartbeats) == 1
        hb_dev = [d for d in fake.heartbeats[0]["devices"] if d["sn"] == "SC500D R11033"][0]
        assert hb_dev["clock_skew_sec"] is not None and 10 <= hb_dev["clock_skew_sec"] <= 20

        dash = DashboardServer(cfg, storage, mgr, bridge)
        dash.cfg.http_host = "127.0.0.1"
        dash.cfg.http_port = 0
        dash.start()
        dash_port = dash._httpd.server_address[1]
        try:
            def _req(method: str, path: str, body=None):
                data = json.dumps(body).encode("utf-8") if body is not None else None
                req = urllib.request.Request(
                    f"http://127.0.0.1:{dash_port}{path}",
                    data=data,
                    headers={"Content-Type": "application/json"},
                    method=method,
                )
                try:
                    with urllib.request.urlopen(req, timeout=5) as r:
                        return r.status, json.loads(r.read().decode("utf-8"))
                except urllib.error.HTTPError as he:
                    return he.code, json.loads(he.read().decode("utf-8"))

            c_post, b_post = await asyncio.to_thread(_req, "POST", "/api/users", {"enrollid": 500, "name": "Test"})
            c_del, b_del = await asyncio.to_thread(_req, "DELETE", "/api/users?enrollid=101")
            c_state, b_state = await asyncio.to_thread(_req, "GET", "/api/state")
            assert c_post == 403 and b_post.get("code") == "REMOTE_MANAGED"
            assert c_del == 403 and b_del.get("code") == "REMOTE_MANAGED"
            assert c_state == 200 and b_state.get("remote_managed") is True
        finally:
            dash._httpd.shutdown()
            dash._httpd.server_close()
        print("[PASS] F2 Test 6: Heartbeat clock skew + dashboard 403 REMOTE_MANAGED guard")

        # Test 7: Live session online truth + clean local_ip (no :port) + mark_all_devices_offline
        fake.heartbeats.clear()
        saved_session = mgr.sessions.pop("SC500D R11033", None)
        storage.upsert_device("SC500D R11033", "192.168.1.112:51204", 1, {"time": dev_time})
        try:
            await bridge.send_heartbeat_once()
            hb_off = [d for d in fake.heartbeats[-1]["devices"] if d["sn"] == "SC500D R11033"][0]
            assert hb_off["online"] is False, f"expected offline when not in mgr.sessions, got {hb_off}"
            assert hb_off["local_ip"] is None or ":" not in hb_off["local_ip"], f"unexpected port in local_ip: {hb_off}"

            mgr.sessions["SC500D R11033"] = saved_session if saved_session is not None else object()
            await bridge.send_heartbeat_once()
            hb_on = [d for d in fake.heartbeats[-1]["devices"] if d["sn"] == "SC500D R11033"][0]
            assert hb_on["online"] is True, f"expected online when in mgr.sessions, got {hb_on}"
            assert hb_on["local_ip"] is None or ":" not in hb_on["local_ip"], f"unexpected port in local_ip: {hb_on}"
        finally:
            if saved_session is not None:
                mgr.sessions["SC500D R11033"] = saved_session
            else:
                mgr.sessions.pop("SC500D R11033", None)

        reset_count = storage.mark_all_devices_offline()
        assert reset_count >= 1
        dev_after = [d for d in storage.list_devices() if d["sn"] == "SC500D R11033"][0]
        assert dev_after["online"] == 0
        print("[PASS] F2 Test 7: Heartbeat live online truth + clean local_ip + mark_all_devices_offline")
    finally:
        storage.close()
        fake.close()


def main():
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        test_1_dpapi_and_config_migration(tmp)
        test_2_card_format_conversions()
        asyncio.run(run_async_tests(tmp))
    print("\nALL 7 F2 REMOTE SYNC TESTS PASSED!")


if __name__ == "__main__":
    main()
