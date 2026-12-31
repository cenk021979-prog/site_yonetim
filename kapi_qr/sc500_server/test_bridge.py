import asyncio
import json
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

import websockets

from config import BridgeConfig
from dashboard import DashboardServer
from qr_auth import generate_signed_offline_qr, generate_totp_qr
from remote_bridge import RemoteCloudBridge
from sc500_ws import SC500WebSocketManager
from storage import BridgeStorage


async def run_all_tests():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        cfg = BridgeConfig(
            ws_host="127.0.0.1",
            ws_port=17788,
            http_host="127.0.0.1",
            http_port=18080,
            remote_enabled=False,
            legacy_shared_qr_enabled=True,
            offline_qr_secret="TEST-SECRET-KEY",
            offline_qr_prefix="GUDE",
            reconcile_on_connect=False,
            db_path=str(tmp_path / "test.db"),
            photos_dir=str(tmp_path / "photos"),
        )
        Path(cfg.photos_dir).mkdir(exist_ok=True)
        storage = BridgeStorage(cfg.db_path)
        storage.set_setting("allow_all_qr", "0")

        # Seed 2 users in local mirror BEFORE device connects
        storage.upsert_user(101, name="Ali Veli", card_no="12345678", pin="4321")
        storage.upsert_user(102, name="Ayse Demir", card_no="87654321")

        mgr = SC500WebSocketManager(cfg, storage)
        remote = RemoteCloudBridge(cfg, storage, mgr)
        dash = DashboardServer(cfg, storage, mgr, remote)

        await mgr.start()
        dash.start()

        try:
            url = f"ws://127.0.0.1:{cfg.ws_port}/pub/chat"

            # ---- TEST 1: Initial reg + automatic delta sync of seeded users ----
            received_cmds = []
            async with websockets.connect(url) as ws:
                await ws.send(json.dumps({
                    "cmd": "reg",
                    "sn": "SC500D-TEST-1",
                    "devinfo": {"modelname": "AiFace", "firmware": "ai518_f40v_v2.20", "useduser": 2},
                }))
                reg_reply = json.loads(await ws.recv())
                assert reg_reply["ret"] == "reg" and reg_reply["result"] is True
                assert reg_reply["nosenduser"] is True and reg_reply["nosendlog"] == 0

                # Respond to delta sync commands:
                # user 101: card (11), pin (10), enableuser, setuserlock
                # user 102: card (11), enableuser, setuserlock
                for _ in range(7):
                    cmd_msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=5))
                    received_cmds.append(cmd_msg)
                    await ws.send(json.dumps({"ret": cmd_msg["cmd"], "sn": "SC500D-TEST-1", "result": True}))

                await asyncio.sleep(0.2)
                dev = storage.get_device("SC500D-TEST-1")
                assert dev["synced_version"] == 2, f"Expected synced_version=2, got {dev['synced_version']}"
                assert sum(1 for c in received_cmds if c["cmd"] == "setuserinfo") == 3
                print("[PASS] Test 1: Initial reg + automatic delta sync")

                # ---- TEST 2B: Dynamic 30s Rotating TOTP-HMAC QR ----
                totp_ok = generate_totp_qr(101, cfg.offline_qr_secret, cfg.offline_qr_prefix, period=30)
                await ws.send(json.dumps({"cmd": "sendqrcode", "sn": "SC500D-TEST-1", "record": totp_ok["qr"]}))
                r_totp = json.loads(await ws.recv())
                assert r_totp["ret"] == "sendqrcode" and r_totp["access"] == 1 and r_totp["username"] == "Ali Veli", r_totp

                totp_old = generate_totp_qr(101, cfg.offline_qr_secret, cfg.offline_qr_prefix, period=30, now_ts=time.time() - 120)
                await ws.send(json.dumps({"cmd": "sendqrcode", "sn": "SC500D-TEST-1", "record": totp_old["qr"]}))
                r_old = json.loads(await ws.recv())
                assert r_old["access"] == 0, f"Old 30s TOTP should be denied: {r_old}"

                # Check /api/users/detail returns rich profile + totp
                det = await asyncio.to_thread(lambda: json.loads(urllib.request.urlopen(f"http://127.0.0.1:{cfg.http_port}/api/users/detail?enrollid=101").read()))
                assert det["ok"] is True and det["user"]["enrollid"] == 101 and det["totp"]["period"] == 30
                print("[PASS] Test 2B: 30s rotating TOTP QR + /api/users/detail")

                # ---- TEST 2: Signed Offline HMAC QR (valid, replay, expired, tampered) ----
                valid_qr = generate_signed_offline_qr(101, ttl_seconds=120, secret=cfg.offline_qr_secret, one_time=True)
                await ws.send(json.dumps({"cmd": "sendqrcode", "sn": "SC500D-TEST-1", "record": valid_qr}))
                r_ok = json.loads(await ws.recv())
                assert r_ok["ret"] == "sendqrcode" and r_ok["access"] == 1 and r_ok["username"] == "Ali Veli", r_ok

                # Replay same one-time QR -> must be denied
                await ws.send(json.dumps({"cmd": "sendqrcode", "sn": "SC500D-TEST-1", "record": valid_qr}))
                r_rep = json.loads(await ws.recv())
                assert r_rep["access"] == 0, f"Replay should be denied: {r_rep}"

                # Expired QR -> must be denied
                exp_qr = generate_signed_offline_qr(101, ttl_seconds=-10, secret=cfg.offline_qr_secret, one_time=False)
                await ws.send(json.dumps({"cmd": "sendqrcode", "sn": "SC500D-TEST-1", "record": exp_qr}))
                r_exp = json.loads(await ws.recv())
                assert r_exp["access"] == 0, f"Expired should be denied: {r_exp}"

                # Tampered QR -> must be denied
                bad_qr = valid_qr[:-2] + ("AA" if not valid_qr.endswith("AA") else "BB")
                await ws.send(json.dumps({"cmd": "sendqrcode", "sn": "SC500D-TEST-1", "record": bad_qr}))
                r_bad = json.loads(await ws.recv())
                assert r_bad["access"] == 0, f"Tampered should be denied: {r_bad}"
                print("[PASS] Test 2: Offline signed HMAC QR (valid, replay, expired, tampered)")

                # ---- TEST 3: Trailing-comma JSON + sendlog idempotency + exact 4-field ACK ----
                raw_log_with_trailing_comma = (
                    '{"cmd":"sendlog","sn":"SC500D-TEST-1","count":1,"logindex":42,'
                    '"record":[{"enrollid":101,"name":"Ali","time":"2026-12-30 10:00:00","mode":3,"inout":0,"event":0},]}'
                )
                await ws.send(raw_log_with_trailing_comma)
                ack1 = json.loads(await ws.recv())
                assert set(ack1.keys()) == {"ret", "result", "cloudtime", "access"}, f"Unexpected ACK keys: {ack1}"
                assert "logindex" not in ack1

                # Send exact same log again -> must be deduplicated
                before_unsynced = storage.count_unsynced_events()
                await ws.send(raw_log_with_trailing_comma)
                ack2 = json.loads(await ws.recv())
                assert ack2["result"] is True
                after_unsynced = storage.count_unsynced_events()
                assert before_unsynced == after_unsynced, "Duplicate punch should not create duplicate DB row"
                print("[PASS] Test 3: Trailing comma sanitization + sendlog idempotency + 4-field ACK")

                # ---- TEST 4: HTTP API open_door + delete user delta sync ----
                async def answer_next(expected_cmd):
                    m = json.loads(await asyncio.wait_for(ws.recv(), timeout=5))
                    assert m["cmd"] == expected_cmd, f"Expected {expected_cmd}, got {m}"
                    await ws.send(json.dumps({"ret": expected_cmd, "sn": "SC500D-TEST-1", "result": True}))
                    return m

                open_task = asyncio.create_task(answer_next("opendoor"))
                req = urllib.request.Request(
                    f"http://127.0.0.1:{cfg.http_port}/api/opendoor",
                    data=json.dumps({"sn": "SC500D-TEST-1", "door_num": 1, "source": "mobile_app"}).encode(),
                    headers={"Content-Type": "application/json"},
                )
                api_res = await asyncio.to_thread(lambda: json.loads(urllib.request.urlopen(req).read()))
                open_msg = await open_task
                assert api_res["ok"] is True and open_msg["doornum"] == 1

                # Delete user 102 via HTTP -> must push deleteuser(backupnum=13) automatically
                del_task = asyncio.create_task(answer_next("deleteuser"))
                del_req = urllib.request.Request(
                    f"http://127.0.0.1:{cfg.http_port}/api/users?enrollid=102",
                    method="DELETE",
                )
                await asyncio.to_thread(lambda: json.loads(urllib.request.urlopen(del_req).read()))
                del_msg = await del_task
                assert del_msg["enrollid"] == 102 and del_msg["backupnum"] == 13
                await asyncio.sleep(0.2)
                assert storage.get_device("SC500D-TEST-1")["synced_version"] == 3
                print("[PASS] Test 4: HTTP open_door + DELETE user automatic delta sync")

            # ---- TEST 5: Reconnect with NO changes -> ZERO commands sent ----
            async with websockets.connect(url) as ws:
                await ws.send(json.dumps({
                    "cmd": "reg",
                    "sn": "SC500D-TEST-1",
                    "devinfo": {"modelname": "AiFace", "firmware": "ai518_f40v_v2.20", "useduser": 1},
                }))
                reg_reply = json.loads(await ws.recv())
                assert reg_reply["result"] is True
                try:
                    unexpected = await asyncio.wait_for(ws.recv(), timeout=1.0)
                    raise AssertionError(f"Expected no commands on unchanged reconnect, got: {unexpected}")
                except asyncio.TimeoutError:
                    pass
                print("[PASS] Test 5: Reconnect with no changes sends ZERO redundant commands")

            # ---- TEST 6: Fresh/replacement device (useduser=0) -> auto FULL sync of active users ----
            async with websockets.connect(url) as ws:
                await ws.send(json.dumps({
                    "cmd": "reg",
                    "sn": "SC500D-NEW-REPLACEMENT",
                    "devinfo": {"modelname": "AiFace", "firmware": "ai518_f40v_v2.20", "useduser": 0},
                }))
                reg_reply = json.loads(await ws.recv())
                assert reg_reply["result"] is True

                # Only user 101 is active now (card + pin + enableuser + lock = 4 cmds); deleted 102 must NOT be pushed
                full_cmds = []
                for _ in range(4):
                    m = json.loads(await asyncio.wait_for(ws.recv(), timeout=5))
                    full_cmds.append(m)
                    await ws.send(json.dumps({"ret": m["cmd"], "sn": "SC500D-NEW-REPLACEMENT", "result": True}))
                await asyncio.sleep(0.2)
                assert all(c["enrollid"] == 101 for c in full_cmds if "enrollid" in c)
                assert storage.get_device("SC500D-NEW-REPLACEMENT")["synced_version"] == 3
                print("[PASS] Test 6: Replacement empty device (useduser=0) auto FULL sync")

            # ---- TEST 7: getalllog pagination stop rule ----
            async with websockets.connect(url) as ws:
                await ws.send(json.dumps({
                    "cmd": "reg",
                    "sn": "SC500D-LOG-TEST",
                    "devinfo": {"modelname": "AiFace", "firmware": "ai518_f40v_v2.20", "useduser": 1},
                }))
                await ws.recv()
                storage.set_device_synced_version("SC500D-LOG-TEST", 3)
                await asyncio.sleep(0.6)

                async def serve_pages():
                    # Page 1: count=3, from=0, to=2
                    m1 = json.loads(await asyncio.wait_for(ws.recv(), timeout=5))
                    assert m1["cmd"] == "getalllog" and m1["stn"] is True
                    await ws.send(json.dumps({
                        "ret": "getalllog", "sn": "SC500D-LOG-TEST", "result": True,
                        "count": 3, "from": 0, "to": 2,
                        "record": [
                            {"enrollid": 101, "time": "2026-12-30 08:01:00", "mode": 3, "inout": 0, "event": 0},
                            {"enrollid": 101, "time": "2026-12-30 08:02:00", "mode": 3, "inout": 0, "event": 0},
                        ],
                    }))
                    # Page 2: count=3, from=2, to=3 -> stops because to >= count
                    m2 = json.loads(await asyncio.wait_for(ws.recv(), timeout=5))
                    assert m2["cmd"] == "getalllog" and m2["stn"] is False
                    await ws.send(json.dumps({
                        "ret": "getalllog", "sn": "SC500D-LOG-TEST", "result": True,
                        "count": 3, "from": 2, "to": 3,
                        "record": [
                            {"enrollid": 101, "time": "2026-12-30 08:03:00", "mode": 3, "inout": 0, "event": 0},
                        ],
                    }))

                pager_task = asyncio.create_task(serve_pages())
                rec_res = await mgr.reconcile_logs("SC500D-LOG-TEST", days_back=1)
                await pager_task
                assert rec_res["ok"] is True and rec_res["seen"] == 3 and rec_res["inserted"] == 3, rec_res
                print("[PASS] Test 7: getalllog pagination stop rule (to >= count)")

            # ---- TEST 8: Flutter Readiness (CORS, strict bools, REST, PNG QR, SSE, PUT, JSON errors, API auth) ----
            base = f"http://127.0.0.1:{cfg.http_port}"

            # 8a. CORS preflight OPTIONS
            def check_cors():
                req = urllib.request.Request(f"{base}/api/users", method="OPTIONS")
                with urllib.request.urlopen(req) as r:
                    return r.status, dict(r.headers)

            status, hdrs = await asyncio.to_thread(check_cors)
            assert status == 204, f"Expected 204 OPTIONS, got {status}"
            assert hdrs.get("Access-Control-Allow-Origin") == "*"
            assert "PUT" in hdrs.get("Access-Control-Allow-Methods", "")
            assert "Authorization" in hdrs.get("Access-Control-Allow-Headers", "")

            # 8b. Clean REST endpoints & strict JSON boolean types (no 0/1 ints for Dart bools)
            devs = await asyncio.to_thread(lambda: json.loads(urllib.request.urlopen(f"{base}/api/devices").read()))
            assert devs["ok"] is True and len(devs["devices"]) >= 1
            assert isinstance(devs["devices"][0]["online"], bool)

            users_res = await asyncio.to_thread(lambda: json.loads(urllib.request.urlopen(f"{base}/api/users").read()))
            assert users_res["ok"] is True and len(users_res["users"]) == 1
            u0 = users_res["users"][0]
            for bfield in ("enabled", "deleted", "qr_enabled", "has_photo", "has_card", "has_pin"):
                assert isinstance(u0[bfield], bool), f"{bfield} must be bool, got {type(u0[bfield])}"

            qrs_res = await asyncio.to_thread(lambda: json.loads(urllib.request.urlopen(f"{base}/api/qrcodes").read()))
            assert qrs_res["ok"] is True and isinstance(qrs_res["qrcodes"], list)

            evs_res = await asyncio.to_thread(
                lambda: json.loads(urllib.request.urlopen(f"{base}/api/events?limit=10&enrollid=101").read())
            )
            assert evs_res["ok"] is True and len(evs_res["events"]) >= 1
            assert isinstance(evs_res["events"][0]["synced"], bool)

            # 8c. Native PNG QR endpoint for Flutter Image.network
            def check_png():
                with urllib.request.urlopen(f"{base}/api/qr/png?text=GUDE-FLUTTER&scale=6") as r:
                    return r.status, r.headers.get("Content-Type"), r.read()

            png_status, png_ct, png_bytes = await asyncio.to_thread(check_png)
            assert png_status == 200 and png_ct == "image/png" and png_bytes.startswith(b"\x89PNG")

            # 8d. PUT /api/users works for RESTful Flutter clients
            def check_put():
                req = urllib.request.Request(
                    f"{base}/api/users",
                    data=json.dumps({"enrollid": 101, "name": "Ali Veli Updated", "card_no": "12345678", "pin": "4321"}).encode(),
                    headers={"Content-Type": "application/json"},
                    method="PUT",
                )
                return json.loads(urllib.request.urlopen(req).read())

            put_res = await asyncio.to_thread(check_put)
            assert put_res["ok"] is True and put_res["user"]["name"] == "Ali Veli Updated"

            # 8e. Invalid query param returns structured JSON 400 (never HTML or dropped socket)
            def check_bad_param():
                try:
                    urllib.request.urlopen(f"{base}/api/users/detail?enrollid=notanumber")
                    return 200, {}
                except urllib.error.HTTPError as e:
                    return e.code, json.loads(e.read().decode("utf-8"))

            bad_code, bad_body = await asyncio.to_thread(check_bad_param)
            assert bad_code == 400 and bad_body.get("ok") is False and bad_body.get("code") == "BAD_REQUEST"

            # 8f. Real-time SSE (/api/stream) delivers connected + live access_event
            sse_received = []

            def read_sse():
                with urllib.request.urlopen(f"{base}/api/stream", timeout=5) as resp:
                    cur_event = ""
                    for raw_line in resp:
                        line = raw_line.decode("utf-8").strip()
                        if line.startswith("event:"):
                            cur_event = line[6:].strip()
                        elif line.startswith("data:"):
                            sse_received.append((cur_event, json.loads(line[5:].strip())))
                            if cur_event == "access_event":
                                break

            sse_task = asyncio.create_task(asyncio.to_thread(read_sse))
            await asyncio.sleep(0.3)
            storage.record_event(
                sn="SC500D-TEST-1",
                kind="remote_open",
                detail="Flutter SSE Test",
                enrollid=101,
                access=1,
                source="flutter_test",
                event_time="2026-12-30 11:00:00",
            )
            await asyncio.wait_for(sse_task, timeout=5)
            assert any(ev[0] == "connected" for ev in sse_received), sse_received
            assert any(ev[0] == "access_event" and ev[1]["detail"] == "Flutter SSE Test" for ev in sse_received), sse_received

            # 8g. Optional local_api_key authentication (401 JSON when missing, 200 with Bearer)
            cfg.local_api_key = "FLUTTER-SECRET-99"
            try:
                def check_unauth():
                    try:
                        urllib.request.urlopen(f"{base}/api/users")
                        return 200, {}
                    except urllib.error.HTTPError as e:
                        return e.code, json.loads(e.read().decode("utf-8"))

                u_code, u_body = await asyncio.to_thread(check_unauth)
                assert u_code == 401 and u_body.get("code") == "UNAUTHORIZED"

                # /api/health stays public for connectivity probes
                h_res = await asyncio.to_thread(lambda: json.loads(urllib.request.urlopen(f"{base}/api/health").read()))
                assert h_res["ok"] is True

                # Authorized with Bearer token succeeds
                def check_auth():
                    req = urllib.request.Request(
                        f"{base}/api/users",
                        headers={"Authorization": "Bearer FLUTTER-SECRET-99"},
                    )
                    return json.loads(urllib.request.urlopen(req).read())

                a_res = await asyncio.to_thread(check_auth)
                assert a_res["ok"] is True
            finally:
                cfg.local_api_key = ""

            # 8h. Deterministic TOTP-HMAC test vector (matches Dart GudeOfflineQr byte-for-byte)
            tv = generate_totp_qr(101, secret="TEST-SECRET-KEY", prefix="GUDE", period=30, now_ts=1700000020)
            assert tv["step"] == 56666667 and tv["remaining_sec"] == 20, tv
            assert tv["qr"].startswith("GUDE30|101|56666667|") and len(tv["qr"].split("|")[3]) == 12

            print("[PASS] Test 8: Flutter Readiness (CORS, bools, REST, PNG QR, PUT, JSON errors, SSE, Bearer auth, TOTP vector)")
            print("\nALL 8 END-TO-END TESTS PASSED!")
        finally:
            dash.stop()
            await remote.stop()
            await mgr.stop()
            storage.close()


if __name__ == "__main__":
    asyncio.run(run_all_tests())
