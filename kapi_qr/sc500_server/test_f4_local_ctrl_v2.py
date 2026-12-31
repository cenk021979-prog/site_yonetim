"""F4 tests: LOCALCTRL_V2 UDP bridge compatibility with SmartKeyPass & Flutter app."""

import asyncio
import json
import socket
import tempfile
import unittest
from pathlib import Path

from config import BridgeConfig
from local_ctrl_v2 import (
    CH_EXPIRE_SEC,
    CH_ROTATE_SEC,
    KAT_CH,
    KAT_SIG_OPEN,
    KAT_SIG_PULSE,
    KAT_TOKEN,
    KAT_UID,
    LocalCtrlV2DeviceState,
    LocalCtrlV2Server,
    compute_local_v2_signature,
    is_private_lan_ip,
    run_kat,
)
from storage import BridgeStorage


class FakeClock:
    def __init__(self, t: float = 100.0):
        self.t = t

    def __call__(self) -> float:
        return self.t

    def advance(self, dt: float) -> None:
        self.t += dt


class TestLocalCtrlV2Unit(unittest.TestCase):
    def test_kat_vectors_match_firmware(self):
        self.assertTrue(run_kat())
        self.assertEqual(compute_local_v2_signature(KAT_TOKEN, "open", KAT_UID, KAT_CH), KAT_SIG_OPEN)
        self.assertEqual(compute_local_v2_signature(KAT_TOKEN, "pulse", KAT_UID, KAT_CH), KAT_SIG_PULSE)
        # Lowercase UID input must be uppercased inside signature message
        self.assertEqual(compute_local_v2_signature(KAT_TOKEN, "open", KAT_UID.lower(), KAT_CH), KAT_SIG_OPEN)

    def test_private_lan_ip_filter(self):
        self.assertTrue(is_private_lan_ip("10.0.0.5"))
        self.assertTrue(is_private_lan_ip("172.16.1.1"))
        self.assertTrue(is_private_lan_ip("192.168.1.112"))
        self.assertTrue(is_private_lan_ip("169.254.10.2"))
        self.assertFalse(is_private_lan_ip("172.15.1.1"))
        self.assertFalse(is_private_lan_ip("172.32.1.1"))
        self.assertFalse(is_private_lan_ip("8.8.8.8"))
        self.assertFalse(is_private_lan_ip("127.0.0.1"))
        self.assertTrue(is_private_lan_ip("127.0.0.1", allow_loopback=True))

    def test_state_rotation_and_expiry(self):
        st = LocalCtrlV2DeviceState()
        st.tick(100.0)
        ch1 = st.ch
        self.assertEqual(len(ch1), 16)

        st.tick(100.0 + CH_ROTATE_SEC)
        ch2 = st.ch
        self.assertNotEqual(ch2, ch1)
        self.assertEqual(st.prev_ch, ch1)
        self.assertTrue(st.matches_challenge(ch1))
        self.assertTrue(st.matches_challenge(ch2))

        st.tick(100.0 + CH_ROTATE_SEC + CH_EXPIRE_SEC)
        self.assertEqual(st.prev_ch, "")
        self.assertFalse(st.matches_challenge(ch1))
        self.assertFalse(st.matches_challenge(ch2))


class _UdpClientProtocol(asyncio.DatagramProtocol):
    def __init__(self, loop: asyncio.AbstractEventLoop):
        self.loop = loop
        self.queue: asyncio.Queue[tuple[dict, tuple[str, int]]] = asyncio.Queue()

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        self.queue.put_nowait((json.loads(data.decode("utf-8")), addr))


class TestLocalCtrlV2Udp(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmpdir.name) / "test_f4.db"
        self.storage = BridgeStorage(self.db_path)
        self.token = "a1b2c3d4e5f60718293a4b5c6d7e8f901122334455667788"
        self.uid = "SC500D_R11033"
        self.sn = "SC500D R11033"
        self.storage.update_device_bridge_binding(
            self.sn,
            local_uid=self.uid,
            local_control_token=self.token,
            door_id=5,
        )
        self.storage.set_device_online(self.sn, 1)

        self.clock = FakeClock(1000.0)
        self.open_calls: list[tuple[str, int, str, str]] = []
        self.next_open_ok = True

        async def fake_open(sn, door_num, source, reason):
            self.open_calls.append((sn, door_num, source, reason))
            return {"ok": self.next_open_ok}

        # Pick a free UDP port on loopback
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.bind(("127.0.0.1", 0))
        self.port = probe.getsockname()[1]
        probe.close()

        self.cfg = BridgeConfig(local_ctrl_enabled=True, local_ctrl_port=self.port)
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
        started = await self.server.start()
        self.assertTrue(started)

        loop = asyncio.get_running_loop()
        self.client_proto = _UdpClientProtocol(loop)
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

    async def test_discover_and_full_open_flow(self):
        # 1. Discover returns current challenge + hw=sc500d
        disc = await self._send_and_recv({"action": "discover", "target_uid": self.uid})
        self.assertTrue(disc["ok"])
        self.assertEqual(disc["device_uid"], self.uid)
        self.assertEqual(disc["hw"], "sc500d")
        self.assertEqual(len(disc["ch"]), 16)

        # 2. Empty ch returns error=challenge + current ch
        chal = await self._send_and_recv(
            {"action": "open", "target_uid": self.uid, "ch": "", "sig": "", "nonce": "n1"}
        )
        self.assertFalse(chal["ok"])
        self.assertEqual(chal["error"], "challenge")
        self.assertEqual(chal["nonce"], "n1")
        ch = chal["ch"]
        self.assertEqual(len(ch), 16)

        # 3. Bad signature returns unauthorized
        bad = await self._send_and_recv(
            {"action": "open", "target_uid": self.uid, "ch": ch, "sig": "0" * 64, "nonce": "n2"}
        )
        self.assertFalse(bad["ok"])
        self.assertEqual(bad["error"], "unauthorized")
        self.assertEqual(len(self.open_calls), 0)

        # 4. Busy/failed relay returns role_mesgul WITHOUT consuming ch
        self.next_open_ok = False
        busy = await self._send_and_recv(
            {
                "action": "open",
                "target_uid": self.uid,
                "ch": ch,
                "sig": compute_local_v2_signature(self.token, "open", self.uid, ch),
                "nonce": "n3",
            }
        )
        self.assertFalse(busy["ok"])
        self.assertEqual(busy["error"], "role_mesgul")
        self.assertEqual(len(self.open_calls), 1)

        # 5. Retry with SAME ch succeeds when relay is free
        self.next_open_ok = True
        sig = compute_local_v2_signature(self.token, "open", self.uid, ch)
        ok_resp = await self._send_and_recv(
            {"action": "open", "target_uid": self.uid, "ch": ch, "sig": sig, "nonce": "n4"}
        )
        self.assertTrue(ok_resp["ok"])
        self.assertEqual(ok_resp["device_uid"], self.uid)
        self.assertEqual(ok_resp["nonce"], "n4")
        self.assertEqual(len(self.open_calls), 2)
        self.assertEqual(self.open_calls[1][2], "sc500_app_local")

        # 6. Duplicate within 3s returns ok:true, duplicate:true without re-firing relay
        self.clock.advance(1.5)
        dup = await self._send_and_recv(
            {"action": "open", "target_uid": self.uid, "ch": ch, "sig": sig, "nonce": "n5"}
        )
        self.assertTrue(dup["ok"])
        self.assertTrue(dup.get("duplicate"))
        self.assertEqual(len(self.open_calls), 2)

        # 7. After 3s window expires, old ch is rejected with challenge error
        self.clock.advance(2.0)
        stale = await self._send_and_recv(
            {"action": "open", "target_uid": self.uid, "ch": ch, "sig": sig, "nonce": "n6"}
        )
        self.assertFalse(stale["ok"])
        self.assertEqual(stale["error"], "challenge")
        self.assertNotEqual(stale["ch"], ch)
        self.assertEqual(len(self.open_calls), 2)

    async def test_non_lan_ip_rejected_without_loopback(self):
        # Directly invoke handle_datagram with allow_loopback=False and public/loopback IP
        self.server.allow_loopback = False
        self.server.handle_datagram(
            json.dumps({"action": "discover", "target_uid": self.uid}).encode("utf-8"),
            ("8.8.8.8", 55555),
        )
        self.server.handle_datagram(
            json.dumps({"action": "discover", "target_uid": self.uid}).encode("utf-8"),
            ("127.0.0.1", 55555),
        )
        self.assertTrue(self.client_proto.queue.empty())


if __name__ == "__main__":
    unittest.main()
