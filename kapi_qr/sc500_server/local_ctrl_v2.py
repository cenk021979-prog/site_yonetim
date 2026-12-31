"""SC500D local bridge implementation of SmartKeyPass LOCALCTRL_V2 (UDP port 8765).

Protocol contract (matches cihaz_kontrol/include/yerel_kontrol_cekirdek.h and
lib/services/local_door_service.dart with zero changes to the mobile app):
  - sig = lowerhex(HMAC-SHA256(key = UTF-8(token), msg = action + "|" + UID_UPPER + "|" + ch))
  - ch = 16 lowercase hex chars (8 random bytes), rotated every 10s, previous expired at 20s,
    and rotated immediately on successful open/pulse.
  - Duplicate window: 3s for identical (action, ch, sig) after acceptance (relay NOT re-fired).
  - Fail-closed: KAT self-test runs at startup; if it fails, all open/pulse requests are rejected.
  - Security: only private LAN IPv4 addresses are accepted (loopback only in unit tests).
  - Secrets: token, sig, and ch are NEVER written to logs.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import inspect
import ipaddress
import json
import re
import secrets
import socket
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Awaitable, Callable, Optional

LOCAL_CTRL_DEFAULT_PORT = 8765
MAX_DATAGRAM_BYTES = 1024
CH_ROTATE_SEC = 10.0
CH_EXPIRE_SEC = 20.0
DUP_WINDOW_SEC = 3.0
BEACON_INTERVAL_SEC = 5.0
CH_LENGTH = 16
SIG_LENGTH = 64

# Public known-answer test (KAT) vectors from yerel_kontrol_cekirdek.h (not real tokens).
KAT_TOKEN = "AbCdEfGhIjKlMnOpQrStUvWxYz0123456789_-AbCdE"
KAT_UID = "240AC4E2E001"
KAT_CH = "0123456789abcdef"
KAT_SIG_OPEN = "92f22b8a741bcc00b1aec15ff573b6ee4d48edea1bba959807489eb3c6fed5f4"
KAT_SIG_PULSE = "3bb6390fa9c7a2135232000306e9a6293e38fabd736edcf7400ecd55c597b881"

# Public LOCALCTRL_V3 KAT vectors (from kapi_qr/test_vectors/localctrl_v3.json; not real tokens).
KAT_V3_USER_CODE = 1042
KAT_V3_USER_KEY = "889b4e52828317d65e5e488c221059723db206d64e60cccd4b484bf640b72b76"
KAT_V3_SIG_OPEN = "e2bcca1c72c472b7c0db132b56e559779cb8ce4ada128f39c6aae1ccd52250be"
KAT_V3_SIG_PULSE = "f8b82162e8ae2913920e3f6ee713083ddf14c06f442781c36829b6b90996ed3a"

_USER_CODE_RE = re.compile(r"^[1-9][0-9]{0,11}$")


def _is_lower_hex(value: Any, length: int) -> bool:
    if not isinstance(value, str) or len(value) != length:
        return False
    return all(("0" <= c <= "9") or ("a" <= c <= "f") for c in value)


def _generate_challenge() -> str:
    return secrets.token_hex(8)


def compute_local_v2_signature(token: str, action: str, uid: str, ch: str) -> str:
    """Computes lowerhex(HMAC-SHA256(UTF-8(token), action|UID_UPPER|ch))."""
    if not token or not action or not uid or not ch:
        return ""
    msg = f"{action}|{uid.strip().upper()}|{ch}".encode("utf-8")
    return hmac.new(token.encode("utf-8"), msg, hashlib.sha256).hexdigest()


def run_kat() -> bool:
    """Runs Known-Answer Test matching firmware yerelKatCalistir(). Fail-closed."""
    try:
        sig_open = compute_local_v2_signature(KAT_TOKEN, "open", KAT_UID, KAT_CH)
        if not hmac.compare_digest(sig_open, KAT_SIG_OPEN):
            return False
        sig_pulse = compute_local_v2_signature(KAT_TOKEN, "pulse", KAT_UID, KAT_CH)
        if not hmac.compare_digest(sig_pulse, KAT_SIG_PULSE):
            return False
        return True
    except Exception:
        return False


def normalize_user_code(value: Any) -> Optional[str]:
    if value is None or isinstance(value, bool):
        return None
    s = str(value).strip()
    return s if _USER_CODE_RE.match(s) else None


def derive_local_v3_user_key(door_token: str, user_code: Any) -> str:
    """Derives lowerhex(HMAC-SHA256(UTF-8(door_token), 'LCv3-user|' + user_code))."""
    u_str = normalize_user_code(user_code)
    if not door_token or not u_str:
        return ""
    msg = f"LCv3-user|{u_str}".encode("utf-8")
    return hmac.new(door_token.encode("utf-8"), msg, hashlib.sha256).hexdigest()


def compute_local_v3_signature(user_key: str, action: str, uid: str, ch: str, user_code: Any) -> str:
    """Computes lowerhex(HMAC-SHA256(UTF-8(user_key), action + '3|' + UID_UPPER + '|' + ch + '|' + user_code))."""
    u_str = normalize_user_code(user_code)
    if not user_key or not u_str or action not in ("open", "pulse") or not uid or not ch:
        return ""
    msg = f"{action}3|{uid.strip().upper()}|{ch}|{u_str}".encode("utf-8")
    return hmac.new(user_key.encode("utf-8"), msg, hashlib.sha256).hexdigest()


def run_kat_v3() -> bool:
    """Runs LOCALCTRL_V3 Known-Answer Test. Fail-closed."""
    try:
        user_key = derive_local_v3_user_key(KAT_TOKEN, KAT_V3_USER_CODE)
        if not hmac.compare_digest(user_key, KAT_V3_USER_KEY):
            return False
        sig_open = compute_local_v3_signature(user_key, "open", KAT_UID, KAT_CH, KAT_V3_USER_CODE)
        if not hmac.compare_digest(sig_open, KAT_V3_SIG_OPEN):
            return False
        sig_pulse = compute_local_v3_signature(user_key, "pulse", KAT_UID, KAT_CH, KAT_V3_USER_CODE)
        if not hmac.compare_digest(sig_pulse, KAT_V3_SIG_PULSE):
            return False
        return True
    except Exception:
        return False


def is_private_lan_ip(ip: str, allow_loopback: bool = False) -> bool:
    """Matches lib/services/local_door_service.dart isPrivateLanAddress()."""
    try:
        addr = ipaddress.IPv4Address(str(ip).strip())
    except Exception:
        return False
    if allow_loopback and addr.is_loopback:
        return True
    octets = addr.packed
    first, second = octets[0], octets[1]
    if first == 10:
        return True
    if first == 172 and 16 <= second <= 31:
        return True
    if first == 192 and second == 168:
        return True
    if first == 169 and second == 254:
        return True
    return False


def _discover_broadcast_addresses() -> list[str]:
    targets = {"255.255.255.255"}
    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            ip = info[4][0]
            if is_private_lan_ip(ip, allow_loopback=False):
                parts = ip.split(".")
                if len(parts) == 4:
                    targets.add(f"{parts[0]}.{parts[1]}.{parts[2]}.255")
    except Exception:
        pass
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.connect(("192.168.1.1", 80))
        ip = probe.getsockname()[0]
        probe.close()
        if is_private_lan_ip(ip, allow_loopback=False):
            parts = ip.split(".")
            targets.add(f"{parts[0]}.{parts[1]}.{parts[2]}.255")
    except Exception:
        pass
    return sorted(targets)


@dataclass
class LocalCtrlV2DeviceState:
    """Challenge & duplicate-window state machine mirroring YerelDurum."""

    ch: str = ""
    prev_ch: str = ""
    ch_started_at: float = 0.0
    last_accept_valid: bool = False
    last_accept_action: str = ""
    last_accept_version: int = 2
    last_accept_user_code: str = ""
    last_accept_ch: str = ""
    last_accept_sig: str = ""
    last_accept_at: float = 0.0

    def reset_challenge(self, now: float) -> None:
        self.ch = _generate_challenge()
        self.prev_ch = ""
        self.ch_started_at = now

    def tick(self, now: float) -> None:
        if not self.ch:
            self.reset_challenge(now)
        else:
            elapsed = now - self.ch_started_at
            if elapsed >= CH_ROTATE_SEC:
                if elapsed >= CH_EXPIRE_SEC:
                    self.prev_ch = ""
                else:
                    self.prev_ch = self.ch
                self.ch = _generate_challenge()
                self.ch_started_at = now

        if self.last_accept_valid and (now - self.last_accept_at) >= DUP_WINDOW_SEC:
            self.last_accept_valid = False

    def is_duplicate(
        self,
        action: str,
        ch: str,
        sig: str,
        now: float,
        version: int = 2,
        user_code: str = "",
    ) -> bool:
        if not (self.last_accept_valid and (now - self.last_accept_at) < DUP_WINDOW_SEC):
            return False
        return (
            action == self.last_accept_action
            and version == self.last_accept_version
            and user_code == self.last_accept_user_code
            and hmac.compare_digest(ch, self.last_accept_ch)
            and hmac.compare_digest(sig, self.last_accept_sig)
        )

    def matches_challenge(self, ch: str) -> bool:
        guncel = hmac.compare_digest(ch, self.ch)
        onceki = bool(self.prev_ch) and hmac.compare_digest(ch, self.prev_ch)
        return guncel or onceki

    def record_accepted(
        self,
        action: str,
        ch: str,
        sig: str,
        now: float,
        version: int = 2,
        user_code: str = "",
    ) -> None:
        self.reset_challenge(now)
        self.last_accept_action = action
        self.last_accept_version = version
        self.last_accept_user_code = user_code
        self.last_accept_ch = ch
        self.last_accept_sig = sig
        self.last_accept_at = now
        self.last_accept_valid = True


class _LocalCtrlDatagramProtocol(asyncio.DatagramProtocol):
    def __init__(self, server: "LocalCtrlV2Server"):
        self.server = server

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        self.server._transport = transport  # type: ignore[assignment]

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        self.server.handle_datagram(data, addr)

    def error_received(self, exc: Exception) -> None:
        self.server._log(f"LOCALCTRL_V2 UDP error: {exc}")


OpenDoorFn = Callable[[str, int, str, str], Awaitable[dict]]


class LocalCtrlV2Server:
    """Asyncio UDP server implementing LOCALCTRL_V2 for bound SC500D devices."""

    def __init__(
        self,
        cfg: Any,
        storage: Any,
        sc500_mgr: Any,
        *,
        host: str = "0.0.0.0",
        port: Optional[int] = None,
        allow_loopback: bool = False,
        open_door_fn: Optional[OpenDoorFn] = None,
        clock: Optional[Callable[[], float]] = None,
    ):
        self.cfg = cfg
        self.storage = storage
        self.sc500_mgr = sc500_mgr
        self.host = host
        self.port = int(port if port is not None else getattr(cfg, "local_ctrl_port", LOCAL_CTRL_DEFAULT_PORT))
        self.allow_loopback = allow_loopback
        self._open_door_fn = open_door_fn
        self._clock = clock or time.monotonic
        self.hmac_ok = run_kat() and run_kat_v3()
        self._states: dict[str, LocalCtrlV2DeviceState] = {}
        self._busy_uids: set[str] = set()
        self._transport: Optional[asyncio.DatagramTransport] = None
        self._beacon_task: Optional[asyncio.Task] = None
        self._running = False
        self._tasks: set[asyncio.Task] = set()

    def _log(self, msg: str) -> None:
        if self.sc500_mgr and hasattr(self.sc500_mgr, "log_console"):
            self.sc500_mgr.log_console("SYS", "LOCALCTRL", msg)
        else:
            print(f"[LOCALCTRL] {msg}", flush=True)

    def _get_state(self, uid: str) -> LocalCtrlV2DeviceState:
        key = uid.strip().upper()
        state = self._states.get(key)
        if state is None:
            state = LocalCtrlV2DeviceState()
            self._states[key] = state
        state.tick(self._clock())
        return state

    def _bound_devices(self) -> list[dict]:
        devices = self.storage.list_devices() if self.storage else []
        mgr_sessions = getattr(self.sc500_mgr, "sessions", None) if self.sc500_mgr is not None else None
        out = []
        for d in devices:
            uid = str(d.get("local_uid") or "").strip().upper()
            if not uid:
                continue
            sn = str(d.get("sn") or "")
            if not self.allow_loopback and isinstance(mgr_sessions, dict):
                is_online = sn in mgr_sessions
            else:
                is_online = bool(d.get("online")) or (isinstance(mgr_sessions, dict) and sn in mgr_sessions)
            out.append({
                "sn": sn,
                "local_uid": uid,
                "token": str(d.get("local_control_token") or ""),
                "online": is_online,
            })
        return out

    def _find_device(self, target_uid: str) -> Optional[dict]:
        uid = target_uid.strip().upper()
        for dev in self._bound_devices():
            if dev["local_uid"] == uid:
                return dev
        return None

    def _send_json(self, payload: dict, addr: tuple[str, int]) -> None:
        if not self._transport:
            return
        try:
            raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
            self._transport.sendto(raw, addr)
        except Exception as exc:
            self._log(f"LOCALCTRL_V2 send failed: {exc}")

    def _with_nonce(self, resp: dict, nonce: Any) -> dict:
        if nonce is not None:
            resp["nonce"] = str(nonce)
        return resp

    def _supported_protos(self) -> list[int]:
        return [2, 3] if getattr(self.cfg, "local_ctrl_accept_v2", True) else [3]

    def build_beacon_payload(self, dev: dict) -> dict:
        state = self._get_state(dev["local_uid"])
        return {
            "device_uid": dev["local_uid"],
            "port": self.port,
            "rssi": -40,
            "ch": state.ch,
            "hw": "sc500d",
            "proto": self._supported_protos(),
        }

    def send_beacons_once(self) -> int:
        if self.allow_loopback or not self._transport or not self.hmac_ok:
            return 0
        sent = 0
        broadcasts = _discover_broadcast_addresses()
        for dev in self._bound_devices():
            if not dev["token"] or not dev["online"]:
                continue
            payload = self.build_beacon_payload(dev)
            raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
            for bcast in broadcasts:
                try:
                    self._transport.sendto(raw, (bcast, self.port))
                    sent += 1
                except Exception:
                    pass
        return sent

    async def _beacon_loop(self) -> None:
        while self._running:
            try:
                self.send_beacons_once()
            except Exception as exc:
                self._log(f"LOCALCTRL_V2 beacon loop error: {exc}")
            await asyncio.sleep(BEACON_INTERVAL_SEC)

    async def start(self) -> bool:
        if not getattr(self.cfg, "local_ctrl_enabled", True):
            self._log("LOCALCTRL_V2 disabled by config.")
            return False
        if not self.hmac_ok:
            self._log("LOCALCTRL_V2 KAT self-test FAILED (fail-closed).")
        loop = asyncio.get_running_loop()
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            sock.bind((self.host, self.port))
            sock.setblocking(False)
            await loop.create_datagram_endpoint(lambda: _LocalCtrlDatagramProtocol(self), sock=sock)
        except OSError as exc:
            self._log(f"LOCALCTRL_V2 UDP bind failed on {self.host}:{self.port} ({exc}); WS/HTTP continue.")
            return False

        self._running = True
        self._beacon_task = asyncio.create_task(self._beacon_loop())
        self._log(f"LOCALCTRL_V2 UDP listening on {self.host}:{self.port} (kat_ok={self.hmac_ok})")
        return True

    async def stop(self) -> None:
        self._running = False
        if self._beacon_task:
            self._beacon_task.cancel()
            try:
                await self._beacon_task
            except (asyncio.CancelledError, Exception):
                pass
            self._beacon_task = None
        for task in list(self._tasks):
            task.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
            self._tasks.clear()
        if self._transport:
            self._transport.close()
            self._transport = None

    def handle_datagram(self, data: bytes, addr: tuple[str, int]) -> None:
        src_ip = addr[0]
        if not is_private_lan_ip(src_ip, allow_loopback=self.allow_loopback):
            return
        if not data or len(data) > MAX_DATAGRAM_BYTES:
            return
        try:
            decoded = json.loads(data.decode("utf-8"))
        except Exception:
            return
        if not isinstance(decoded, dict):
            return

        action = str(decoded.get("action") or "").strip().lower()
        target_uid = str(decoded.get("target_uid") or decoded.get("device_uid") or "").strip().upper()
        if not action or not target_uid:
            return

        dev = self._find_device(target_uid)
        if dev is None:
            return

        if action == "discover":
            state = self._get_state(dev["local_uid"])
            self._send_json(
                {
                    "ok": True,
                    "device_uid": dev["local_uid"],
                    "ch": state.ch,
                    "hw": "sc500d",
                    "port": self.port,
                    "proto": self._supported_protos(),
                    "online": dev["online"],
                },
                addr,
            )
            return

        if action not in ("open", "pulse"):
            return

        ch = decoded.get("ch")
        sig = decoded.get("sig")
        nonce = decoded.get("nonce")
        raw_version = decoded.get("v")
        raw_src = str(decoded.get("src") or "").strip().lower()
        event_source = "sc500_nfc_tap_local" if raw_src == "nfc_tap" else "sc500_app_local"
        now = self._clock()
        uid = dev["local_uid"]
        state = self._get_state(uid)

        # (1) Token missing or KAT failed (fail-closed)
        if not dev["token"] or not self.hmac_ok:
            self._send_json(
                self._with_nonce(
                    {
                        "ok": False,
                        "error": "unauthorized",
                        "device_uid": uid,
                        "local_control_available": False,
                    },
                    nonce,
                ),
                addr,
            )
            return

        # Protocol version selection: v=3 or legacy v2 (v omitted / v=2)
        if raw_version == 3:
            proto_version = 3
        elif raw_version is None or raw_version == 2:
            if not getattr(self.cfg, "local_ctrl_accept_v2", True):
                self._send_json(
                    self._with_nonce({"ok": False, "error": "unauthorized", "device_uid": uid}, nonce),
                    addr,
                )
                return
            proto_version = 2
        else:
            self._send_json(
                self._with_nonce({"ok": False, "error": "unauthorized", "device_uid": uid}, nonce),
                addr,
            )
            return

        user_code_str = ""
        user_code_int: Optional[int] = None
        if proto_version == 3:
            u_norm = normalize_user_code(decoded.get("u"))
            if not u_norm:
                self._send_json(
                    self._with_nonce({"ok": False, "error": "unauthorized", "device_uid": uid}, nonce),
                    addr,
                )
                return
            user_code_str = u_norm
            user_code_int = int(u_norm)

        ch_ok = _is_lower_hex(ch, CH_LENGTH)
        sig_ok = _is_lower_hex(sig, SIG_LENGTH)

        # (2) Duplicate check BEFORE challenge validation (ch was already rotated on accept)
        if ch_ok and sig_ok and state.is_duplicate(action, ch, sig, now, version=proto_version, user_code=user_code_str):
            self._send_json(
                self._with_nonce({"ok": True, "duplicate": True, "device_uid": uid}, nonce),
                addr,
            )
            return

        # (3) Challenge validity check
        if not ch_ok or not state.matches_challenge(ch):
            self._send_json(
                self._with_nonce(
                    {"ok": False, "error": "challenge", "device_uid": uid, "ch": state.ch},
                    nonce,
                ),
                addr,
            )
            return

        # (4) Constant-time HMAC verification (before revocation/validity lookup to prevent user enumeration)
        if not sig_ok:
            self._send_json(
                self._with_nonce({"ok": False, "error": "unauthorized", "device_uid": uid}, nonce),
                addr,
            )
            return

        if proto_version == 3:
            user_key = derive_local_v3_user_key(dev["token"], user_code_str)
            expected = compute_local_v3_signature(user_key, action, uid, ch, user_code_str)
        else:
            expected = compute_local_v2_signature(dev["token"], action, uid, ch)

        if not expected or not hmac.compare_digest(expected, sig):
            self._send_json(
                self._with_nonce({"ok": False, "error": "unauthorized", "device_uid": uid}, nonce),
                addr,
            )
            return

        # (4b) Authenticated v3 revocation & validity checks
        if proto_version == 3 and user_code_int is not None:
            if self.storage and hasattr(self.storage, "get_revoked_user_codes"):
                if user_code_int in self.storage.get_revoked_user_codes():
                    self._send_json(
                        self._with_nonce({"ok": False, "error": "user_revoked", "device_uid": uid}, nonce),
                        addr,
                    )
                    return
            if self.storage and hasattr(self.storage, "get_user_by_user_code"):
                u_row = self.storage.get_user_by_user_code(user_code_int)
                if u_row is not None:
                    if int(u_row.get("deleted") or 0) == 1 or int(u_row.get("enabled", 1) or 0) == 0:
                        self._send_json(
                            self._with_nonce({"ok": False, "error": "user_revoked", "device_uid": uid}, nonce),
                            addr,
                        )
                        return
                    now_s = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    vf = str(u_row.get("valid_from") or "").strip()
                    vt = str(u_row.get("valid_to") or "").strip()
                    if (vf and now_s < vf) or (vt and now_s > vt):
                        self._send_json(
                            self._with_nonce({"ok": False, "error": "unauthorized", "device_uid": uid}, nonce),
                            addr,
                        )
                        return

        # (5) Relay trigger with busy guard (challenge is NOT consumed if busy/failed)
        if uid in self._busy_uids:
            self._send_json(
                self._with_nonce({"ok": False, "error": "role_mesgul", "device_uid": uid}, nonce),
                addr,
            )
            return

        self._busy_uids.add(uid)
        task = asyncio.create_task(
            self._execute_open(
                dev, state, action, ch, sig, nonce, addr, proto_version, user_code_str, user_code_int, event_source
            )
        )
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _invoke_open_fn(
        self,
        open_fn: OpenDoorFn,
        sn: str,
        reason: str,
        user_code: Optional[int],
        event_source: str = "sc500_app_local",
    ) -> dict:
        try:
            sig_params = inspect.signature(open_fn).parameters
            accepts_user_code = "user_code" in sig_params or any(
                p.kind == inspect.Parameter.VAR_KEYWORD for p in sig_params.values()
            )
        except (TypeError, ValueError):
            accepts_user_code = False

        if accepts_user_code:
            return await open_fn(sn, 1, event_source, reason, user_code=user_code)  # type: ignore[call-arg]
        return await open_fn(sn, 1, event_source, reason)

    async def _execute_open(
        self,
        dev: dict,
        state: LocalCtrlV2DeviceState,
        action: str,
        ch: str,
        sig: str,
        nonce: Any,
        addr: tuple[str, int],
        proto_version: int = 2,
        user_code_str: str = "",
        user_code_int: Optional[int] = None,
        event_source: str = "sc500_app_local",
    ) -> None:
        uid = dev["local_uid"]
        sn = dev["sn"]
        try:
            open_fn = self._open_door_fn or self.sc500_mgr.open_door
            reason = f"localctrl_v{proto_version} {action}"
            res = await self._invoke_open_fn(open_fn, sn, reason, user_code_int, event_source)
            if not res or not res.get("ok"):
                self._send_json(
                    self._with_nonce({"ok": False, "error": "role_mesgul", "device_uid": uid}, nonce),
                    addr,
                )
                return
        except Exception as exc:
            self._log(f"LOCALCTRL_V2 open_door error for {sn}: {exc}")
            self._send_json(
                self._with_nonce({"ok": False, "error": "role_mesgul", "device_uid": uid}, nonce),
                addr,
            )
            return
        finally:
            self._busy_uids.discard(uid)

        # (6) Success: rotate challenge immediately and record duplicate window
        state.record_accepted(action, ch, sig, self._clock(), version=proto_version, user_code=user_code_str)
        self._send_json(
            self._with_nonce({"ok": True, "device_uid": uid, "hw": "sc500d"}, nonce),
            addr,
        )
