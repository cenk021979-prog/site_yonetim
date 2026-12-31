"""F4b tests: LOCALCTRL_V3 cross-language vectors, user_key, revocation & v2 back-compat."""

import asyncio
import json
import socket
import tempfile
import unittest
from pathlib import Path

from config import BridgeConfig
from local_ctrl_v2 import (
    LocalCtrlV2Server,
    compute_local_v2_signature,
    compute_local_v3_signature,
    derive_local_v3_user_key,
    run_kat,
    run_kat_v3,
)
from storage import BridgeStorage


class FakeClock:
    def __init__(self, t: float = 2000.0):
        self.t = t

    def __call__(self) -> float:
        return self.t

    def advance(self, dt: float) -> None:
        self.t += dt


class TestLocalCtrlV3Vectors(unittest.TestCase):
    def test_shared_vectors_file(self):
        vec_path = Path(__file__).resolve().parent.parent / "test_vectors" / "localctrl_v3.json"
        data = json.loads(vec_path.read_text(encoding="utf-8"))
        self.assertEqual(data["version"], 3)
        self.assertTrue(run_kat())
        self.assertTrue(run_kat_v3())
        for v in data["vectors"]:
            uk = derive_local_v3_user_key(v["door_token"], v["user_code"])
            self.assertEqual(uk, v["expected_user_key"], v["name"])
            sig = compute_local_v3_signature(uk, v["action"], v["uid"], v["ch"], v["user_code"])
            self.assertEqual(sig, v["expected_sig"], v["name"])


class _UdpClientProtocol(asyncio.DatagramProtocol):
    def __init__(self):
        self.queue: asyncio.Queue[tuple[dict, tuple[str, int]]] = asyncio.Queue()

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        self.queue.put_nowait((json.loads(data.decode("utf-8")), addr))


class TestLocalCtrlV3Udp(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.storage = BridgeStorage(Path(self.tmpdir.name) / "test_f4b.db")
        self.token = "f4testtoken0123456789abcdef0123456789abcdef012345"
        self.uid = "SC500D_R11033"
        self.sn = "SC500D R11033"
        self.storage.update_device_bridge_binding(
            self.sn,
            local_uid=self.uid,
            local_control_token=self.token,
            door_id=5,
        )
        self.storage.set_device_online(self.sn, 1)

        self.clock = FakeClock()
        self.open_calls: list[dict] = []
        self.next_open_ok = True

        async def fake_open(sn, door_num, source, reason, user_code=None):
            self.open_calls.append({"sn": sn, "door_num": door_num, "source": source, "reason": reason, "user_code": user_code})
            return {"ok": self.next_open_ok}

        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.bind(("127.0.0.1", 0))
        self.port = probe.getsockname()[1]
        probe.close()

        self.cfg = BridgeConfig(local_ctrl_enabled=True, local_ctrl_port=self.port, local_ctrl_accept_v2=True)
        self.server = LocalCtrlV2Server(
            self.cfg,
            self.storage,
            None,
            host="127.0.0.1",
            port=self.port,
            allow_loopback=True,
            open_door_fn=fake_open,
            clock=self.clock,
        )
        self.assertTrue(await self.server.start())

        loop = asyncio.get_running_loop()
        self.client_proto = _UdpClientProtocol()
        self.client_transport, _ = await loop.create_datagram_endpoint(
            lambda: self.client_proto,
            local_addr=("127.0.0.1", 0),
        )

    async def asyncTearDown(self):
        self.client_transport.close()
        await self.server.stop()
        self.storage.close()
        self.tmpdir.cleanup()

    async def _send_and_recv(self, payload: dict) -> dict:
        self.client_transport.sendto(json.dumps(payload).encode("utf-8"), ("127.0.0.1", self.port))
        resp, _ = await asyncio.wait_for(self.client_proto.queue.get(), timeout=1.0)
        return resp

    async def test_v3_full_flow_duplicate_busy_and_revocation(self):
        # Discover advertises proto [2, 3]
        disc = await self._send_and_recv({"action": "discover", "target_uid": self.uid})
        self.assertEqual(disc["proto"], [2, 3])
        ch = disc["ch"]

        # Beacon payload also advertises proto [2, 3]
        beacon = self.server.build_beacon_payload({"local_uid": self.uid})
        self.assertEqual(beacon["proto"], [2, 3])

        # Empty ch -> challenge reply
        chal = await self._send_and_recv(
            {"action": "open", "v": 3, "target_uid": self.uid, "ch": "", "u": "77", "sig": "", "nonce": "a1"}
        )
        self.assertFalse(chal["ok"])
        self.assertEqual(chal["error"], "challenge")
        ch = chal["ch"]

        uk77 = derive_local_v3_user_key(self.token, 77)
        sig77 = compute_local_v3_signature(uk77, "open", self.uid, ch, 77)

        # Busy relay does not consume ch
        self.next_open_ok = False
        busy = await self._send_and_recv(
            {"action": "open", "v": 3, "target_uid": self.uid, "ch": ch, "u": "77", "sig": sig77, "nonce": "a2"}
        )
        self.assertEqual(busy["error"], "role_mesgul")
        self.assertEqual(len(self.open_calls), 1)

        # Retry with same ch succeeds and records user_code=77
        self.next_open_ok = True
        ok_resp = await self._send_and_recv(
            {"action": "open", "v": 3, "target_uid": self.uid, "ch": ch, "u": "77", "sig": sig77, "nonce": "a3"}
        )
        self.assertTrue(ok_resp["ok"])
        self.assertEqual(self.open_calls[1]["user_code"], 77)
        self.assertEqual(self.open_calls[1]["source"], "sc500_app_local")

        # Duplicate within 3s does not re-fire relay
        self.clock.advance(1.0)
        dup = await self._send_and_recv(
            {"action": "open", "v": 3, "target_uid": self.uid, "ch": ch, "u": "77", "sig": sig77, "nonce": "a4"}
        )
        self.assertTrue(dup["ok"])
        self.assertTrue(dup.get("duplicate"))
        self.assertEqual(len(self.open_calls), 2)

        # Revoke user 77; user 77 rejected with user_revoked, user 88 still opens
        self.storage.set_revoked_user_codes([77])
        disc2 = await self._send_and_recv({"action": "discover", "target_uid": self.uid})
        ch2 = disc2["ch"]
        rev = await self._send_and_recv(
            {
                "action": "open",
                "v": 3,
                "target_uid": self.uid,
                "ch": ch2,
                "u": "77",
                "sig": compute_local_v3_signature(uk77, "open", self.uid, ch2, 77),
                "nonce": "a5",
            }
        )
        self.assertFalse(rev["ok"])
        self.assertEqual(rev["error"], "user_revoked")

        uk88 = derive_local_v3_user_key(self.token, 88)
        ok88 = await self._send_and_recv(
            {
                "action": "open",
                "v": 3,
                "target_uid": self.uid,
                "ch": ch2,
                "u": "88",
                "sig": compute_local_v3_signature(uk88, "open", self.uid, ch2, 88),
                "nonce": "a6",
            }
        )
        self.assertTrue(ok88["ok"])
        self.assertEqual(self.open_calls[2]["user_code"], 88)

    async def test_v2_back_compat_and_disable_flag(self):
        disc = await self._send_and_recv({"action": "discover", "target_uid": self.uid})
        ch = disc["ch"]
        sig_v2 = compute_local_v2_signature(self.token, "open", self.uid, ch)
        ok_v2 = await self._send_and_recv(
            {"action": "open", "target_uid": self.uid, "ch": ch, "sig": sig_v2, "nonce": "b1"}
        )
        self.assertTrue(ok_v2["ok"])
        self.assertIsNone(self.open_calls[0]["user_code"])

        # Turn off accept_v2 -> discover advertises [3], v2 rejected
        self.cfg.local_ctrl_accept_v2 = False
        disc2 = await self._send_and_recv({"action": "discover", "target_uid": self.uid})
        self.assertEqual(disc2["proto"], [3])
        ch2 = disc2["ch"]
        rejected = await self._send_and_recv(
            {
                "action": "open",
                "target_uid": self.uid,
                "ch": ch2,
                "sig": compute_local_v2_signature(self.token, "open", self.uid, ch2),
                "nonce": "b2",
            }
        )
        self.assertFalse(rejected["ok"])
        self.assertEqual(rejected["error"], "unauthorized")
        self.assertEqual(len(self.open_calls), 1)

    async def test_v3_nfc_tap_source_propagates(self):
        disc = await self._send_and_recv({"action": "discover", "target_uid": self.uid})
        ch = disc["ch"]
        uk77 = derive_local_v3_user_key(self.token, 77)
        sig77 = compute_local_v3_signature(uk77, "open", self.uid, ch, 77)
        ok_resp = await self._send_and_recv(
            {
                "action": "open",
                "v": 3,
                "src": "nfc_tap",
                "target_uid": self.uid,
                "ch": ch,
                "u": "77",
                "sig": sig77,
                "nonce": "nfc1",
            }
        )
        self.assertTrue(ok_resp["ok"])
        self.assertEqual(self.open_calls[0]["source"], "sc500_nfc_tap_local")
        self.assertEqual(self.open_calls[0]["user_code"], 77)


if __name__ == "__main__":
    unittest.main()
