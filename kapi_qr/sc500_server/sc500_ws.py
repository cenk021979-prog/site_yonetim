import asyncio
import base64
import ipaddress
import json
import re
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Optional

import websockets

from config import BridgeConfig
from log_redact import redact_payload, redact_text
from qr_auth import verify_qr
from storage import BridgeStorage, now_str

IP_INT_FIELDS = {
    "netipaddress",
    "netmask",
    "netgateway",
    "wlan_ip_address",
    "wlan_net_mask",
    "wlan_gateway",
    "serverip",
    "dns_server_ip",
    "gprs_ipaddress",
}


def sanitize_json(raw: str) -> str:
    return re.sub(r",\s*([}\]])", r"\1", raw)


def _maybe_int(val: str):
    s = str(val).strip()
    if s.isdigit():
        return int(s)
    return s


def int_to_ip(val: Any) -> str:
    try:
        n = int(val)
        if n <= 0:
            return "0.0.0.0"
        return str(ipaddress.IPv4Address(n))
    except Exception:
        return str(val or "0.0.0.0")


def ip_to_int(val: Any) -> int:
    if isinstance(val, int):
        return val
    s = str(val or "").strip()
    if not s or s == "0.0.0.0":
        return 0
    if s.isdigit():
        return int(s)
    return int(ipaddress.IPv4Address(s))


@dataclass
class DeviceSession:
    sn: str
    ws: Any
    ip: str
    path: str
    connected_at: str
    last_seen: str
    devinfo: dict = field(default_factory=dict)
    cmd_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    pending_ret: Optional[str] = None
    pending_future: Optional[asyncio.Future] = None
    users_snapshot: list = field(default_factory=list)


class SC500WebSocketManager:
    """
    Full-featured SC500D WebSocket manager (ws://0.0.0.0:7788/pub/chat).
    Supports 100% of device web UI capabilities over WebSocket:
      - Device settings (getdevinfo / setdevinfo with full read-modify-write + IPv4 helpers)
      - Access & door lock settings (getdevlock / setdevlock: relay delay, sensor, Wiegand, dayzone, weekzone, lockgroup)
      - Capacity metrics (getdevcap)
      - Users (getuserlist, getuserinfo, setuserinfo [card/pin/photo], enableuser, deleteuser, getuserlock/setuserlock)
      - Automatic delta user sync on reg (and full sync on empty/replacement device)
      - Live QR auth (sendqrcode) & idempotent punch logging (sendlog) + getalllog reconciliation
      - Maintenance (settime, reboot, cleanlog, cleanlogphoto, cleanuser, cleanadmin, initsys)
    """

    def __init__(self, cfg: BridgeConfig, storage: BridgeStorage):
        self.cfg = cfg
        self.storage = storage
        self.sessions: dict[str, DeviceSession] = {}
        self.console = deque(maxlen=200)
        self.loop: Optional[asyncio.AbstractEventLoop] = None
        self.on_event_callback: Optional[Callable[[dict], None]] = None
        self.device_warnings: dict[str, list[str]] = {}
        self._sync_locks: dict[str, asyncio.Lock] = {}
        self._post_reg_handles: dict[str, asyncio.Task] = {}
        self._server = None

    def is_device_allowed(self, sn: str, peer_ip: str) -> bool:
        allowlist = getattr(self.cfg, "allowed_devices", None) or []
        if not allowlist:
            return True
        peer_host = str(peer_ip or "").rsplit(":", 1)[0].strip()
        target_sn = str(sn or "").strip()
        for entry in allowlist:
            if isinstance(entry, str):
                if entry.strip() == target_sn:
                    return True
            elif isinstance(entry, dict):
                entry_sn = str(entry.get("sn") or "").strip()
                entry_ip = str(entry.get("ip") or "").strip()
                if entry_sn and entry_sn == target_sn and (not entry_ip or entry_ip == peer_host):
                    return True
        return False

    def log_console(self, direction: str, sn: str, payload: Any):
        if isinstance(payload, (dict, list)):
            text = json.dumps(redact_payload(payload), ensure_ascii=False)
        else:
            text = redact_text(str(payload))
        if len(text) > 500:
            text = text[:500] + "... [truncated]"
        entry = {"ts": now_str(), "dir": direction, "sn": sn, "msg": text}
        self.console.appendleft(entry)
        print(f"[{entry['ts']}] {direction} [{sn}] {text}", flush=True)

    async def start(self):
        self.loop = asyncio.get_running_loop()
        self._server = await websockets.serve(
            self._handle_connection,
            self.cfg.ws_host,
            self.cfg.ws_port,
            max_size=16 * 1024 * 1024,
            ping_interval=None,
            ping_timeout=None,
        )
        self.log_console("SYS", "SERVER", f"SC500D WebSocket listening on ws://{self.cfg.ws_host}:{self.cfg.ws_port}")
        if not (getattr(self.cfg, "allowed_devices", None) or []):
            self.log_console("WARN", "SEC", "allowed_devices bos — tum cihazlar kabul ediliyor (saha icin SN+IP tanimlayin).")

    async def stop(self):
        if self._server:
            self._server.close()
            await self._server.wait_closed()
            self._server = None

    async def _send_raw(self, ws, sn: str, obj: dict):
        text = json.dumps(obj, ensure_ascii=False)
        self.log_console("TX ->", sn, obj)
        await ws.send(text)

    async def send_command(
        self,
        sn: str,
        payload: dict,
        expect_ret: Optional[str] = None,
        timeout: Optional[float] = None,
        no_wait: bool = False,
    ) -> dict:
        session = self.sessions.get(sn)
        if not session:
            return {"ok": False, "error": f"Cihaz bagli degil: {sn}"}

        ret_name = expect_ret or payload.get("cmd")
        wait_timeout = timeout or self.cfg.device_cmd_timeout_sec

        async with session.cmd_lock:
            if no_wait:
                try:
                    await self._send_raw(session.ws, sn, payload)
                    return {"ok": True, "reply": {"note": "sent without waiting"}}
                except Exception as exc:
                    return {"ok": False, "error": str(exc)}

            fut = asyncio.get_running_loop().create_future()
            session.pending_ret = ret_name
            session.pending_future = fut
            try:
                await self._send_raw(session.ws, sn, payload)
                reply = await asyncio.wait_for(fut, timeout=wait_timeout)
                return {"ok": bool(reply.get("result", False)), "reply": reply}
            except asyncio.TimeoutError:
                return {"ok": False, "error": f"Timeout ({wait_timeout}s) waiting for ret={ret_name}"}
            except Exception as exc:
                return {"ok": False, "error": str(exc)}
            finally:
                if session.pending_future is fut:
                    session.pending_future = None
                    session.pending_ret = None

    # ---------- Door Control ----------

    async def open_door(
        self,
        sn: str,
        door_num: int = 1,
        source: str = "local_panel",
        reason: str = "",
        user_code: Optional[int] = None,
        request_id: Optional[str] = None,
    ) -> dict:
        clean_sn = (sn or "").strip()
        if not clean_sn:
            return {"ok": False, "error": "Cihaz seri numarasi (sn) bos."}
        payload = {"cmd": "opendoor", "doornum": int(door_num)} if door_num else {"cmd": "opendoor"}
        res = await self.send_command(clean_sn, payload, expect_ret="opendoor")
        ev_uid = f"open:{clean_sn}:{request_id}" if request_id else f"open:{clean_sn}:{uuid.uuid4().hex}"
        self.storage.record_event(
            sn=clean_sn,
            kind="opendoor",
            detail=f"Uzaktan kapi acma ({source}) door={door_num} ok={res.get('ok')} {reason}".strip(),
            access=1 if res.get("ok") else 0,
            source=source,
            raw_json=json.dumps(res, ensure_ascii=False),
            event_uid=ev_uid,
            needs_remote_sync=bool(res.get("ok")) and (source != "remote_bridge"),
            user_code=user_code,
        )
        return res

    # ---------- Full Device Settings (getdevinfo / setdevinfo) ----------

    async def get_device_info(self, sn: str) -> dict:
        res = await self.send_command(sn, {"cmd": "getdevinfo"}, expect_ret="getdevinfo")
        if not res.get("ok"):
            return res
        raw = dict(res["reply"])
        formatted = dict(raw)
        for k in IP_INT_FIELDS:
            if k in formatted:
                formatted[k + "_str"] = int_to_ip(formatted[k])
        return {"ok": True, "settings": formatted}

    async def update_device_info(self, sn: str, changes: dict) -> dict:
        """
        Safe full read-modify-write for Timmy setdevinfo:
        1. Fetch current full getdevinfo
        2. Convert any dotted IPv4 strings for IP_INT_FIELDS to 32-bit int
        3. Send complete top-level payload with cmd='setdevinfo'
        4. Read back getdevinfo to confirm applied values
        """
        cur = await self.send_command(sn, {"cmd": "getdevinfo"}, expect_ret="getdevinfo")
        if not cur.get("ok"):
            return {"ok": False, "error": f"Mevcut ayarlar okunamadi: {cur.get('error')}"}

        full_cfg = {k: v for k, v in cur["reply"].items() if k not in ("ret", "sn", "result")}
        for k, v in (changes or {}).items():
            if k.endswith("_str") and k[:-4] in IP_INT_FIELDS:
                full_cfg[k[:-4]] = ip_to_int(v)
            elif k in IP_INT_FIELDS:
                full_cfg[k] = ip_to_int(v)
            elif k not in ("cmd", "ret", "sn", "result"):
                # Preserve integer type if original field was int and incoming is numeric string
                if isinstance(full_cfg.get(k), int) and isinstance(v, str) and v.lstrip("-").isdigit():
                    full_cfg[k] = int(v)
                elif isinstance(full_cfg.get(k), int) and isinstance(v, bool):
                    full_cfg[k] = 1 if v else 0
                else:
                    full_cfg[k] = v

        payload = {"cmd": "setdevinfo", **full_cfg}
        set_res = await self.send_command(sn, payload, expect_ret="setdevinfo")
        if not set_res.get("ok"):
            return {"ok": False, "error": f"setdevinfo basarisiz: {set_res}"}

        verify = await self.get_device_info(sn)
        self.storage.record_event(
            sn=sn,
            kind="settings",
            detail=f"Cihaz ayarlari guncellendi ({', '.join(list(changes.keys())[:8])})",
            source="local_panel",
            needs_remote_sync=False,
        )
        return {"ok": True, "settings": verify.get("settings", {})}

    # ---------- Door Lock & Timezones (getdevlock / setdevlock) ----------

    async def get_device_lock(self, sn: str) -> dict:
        res = await self.send_command(sn, {"cmd": "getdevlock"}, expect_ret="getdevlock")
        if not res.get("ok"):
            return res
        return {"ok": True, "lock": res["reply"]}

    async def update_device_lock(self, sn: str, changes: dict) -> dict:
        cur = await self.send_command(sn, {"cmd": "getdevlock"}, expect_ret="getdevlock")
        if not cur.get("ok"):
            return {"ok": False, "error": f"Kilit ayarlari okunamadi: {cur.get('error')}"}

        full_lock = {k: v for k, v in cur["reply"].items() if k not in ("ret", "sn", "result")}
        for k, v in (changes or {}).items():
            if k not in ("cmd", "ret", "sn", "result"):
                if isinstance(full_lock.get(k), int) and isinstance(v, str) and v.lstrip("-").isdigit():
                    full_lock[k] = int(v)
                else:
                    full_lock[k] = v

        payload = {"cmd": "setdevlock", **full_lock}
        set_res = await self.send_command(sn, payload, expect_ret="setdevlock")
        if not set_res.get("ok"):
            return {"ok": False, "error": f"setdevlock basarisiz: {set_res}"}

        verify = await self.get_device_lock(sn)
        self.storage.record_event(
            sn=sn,
            kind="lock_settings",
            detail=f"Kapi/Access ayarlari guncellendi ({', '.join(list(changes.keys())[:8])})",
            source="local_panel",
            needs_remote_sync=False,
        )
        return {"ok": True, "lock": verify.get("lock", {})}

    # ---------- Capacity (getdevcap) ----------

    async def get_device_capacity(self, sn: str) -> dict:
        res = await self.send_command(sn, {"cmd": "getdevcap"}, expect_ret="getdevcap")
        if not res.get("ok"):
            return res
        return {"ok": True, "capacity": res["reply"]}

    # ---------- Device Users Inspection, Import & Per-User Controls ----------

    async def fetch_device_users(self, sn: str, with_details: bool = True, import_to_local: bool = False) -> dict:
        """Reads all users stored on SC500D flash via paged getuserlist + optional getuserinfo."""
        raw_items = []
        first = True
        while True:
            res = await self.send_command(
                sn,
                {"cmd": "getuserlist", "stn": first},
                expect_ret="getuserlist",
            )
            first = False
            if not res.get("ok"):
                return {"ok": False, "error": res.get("error", "getuserlist failed")}
            reply = res["reply"]
            recs = reply.get("record", []) or []
            raw_items.extend(recs)
            if not recs or int(reply.get("count", 0)) == 0:
                break

        # Group by enrollid
        grouped: dict[int, dict] = {}
        for item in raw_items:
            eid = int(item["enrollid"])
            bnum = int(item["backupnum"])
            admin = int(item.get("admin", 0) or 0)
            entry = grouped.setdefault(
                eid,
                {"enrollid": eid, "name": "", "admin": admin, "card_no": "", "pin": "", "has_photo": False, "backupnums": []},
            )
            if bnum not in entry["backupnums"]:
                entry["backupnums"].append(bnum)
            if bnum == 50:
                entry["has_photo"] = True

            if with_details and bnum in (10, 11, 50):
                uinfo = await self.send_command(
                    sn,
                    {"cmd": "getuserinfo", "enrollid": eid, "backupnum": bnum},
                    expect_ret="getuserinfo",
                )
                if uinfo.get("ok"):
                    r = uinfo["reply"]
                    if r.get("name"):
                        entry["name"] = str(r["name"])
                    if bnum == 11 and r.get("record") is not None:
                        entry["card_no"] = str(r["record"])
                    elif bnum == 10 and r.get("record") is not None:
                        entry["pin"] = str(r["record"])
                    elif bnum == 50 and r.get("record"):
                        entry["photo_b64"] = str(r["record"])

        users_out = sorted(grouped.values(), key=lambda x: x["enrollid"])

        if import_to_local:
            for u in users_out:
                self.storage.upsert_user(
                    enrollid=u["enrollid"],
                    name=u["name"] or f"Uye #{u['enrollid']}",
                    card_no=u["card_no"],
                    pin=u["pin"],
                    admin=u["admin"],
                    photo_b64=u.get("photo_b64", ""),
                )
            # Mark device synced up to current version since these just came from it
            self.storage.set_device_synced_version(sn, self.storage.get_current_user_version())

        # Strip big base64 from summary list response (return flag only)
        summary = [{k: v for k, v in u.items() if k != "photo_b64"} for u in users_out]
        return {"ok": True, "count": len(summary), "users": summary}

    async def set_user_enabled(self, sn: str, enrollid: int, enabled: bool) -> dict:
        return await self.send_command(
            sn,
            {"cmd": "enableuser", "enrollid": int(enrollid), "enflag": 1 if enabled else 0},
            expect_ret="enableuser",
        )

    async def get_user_lock(self, sn: str, enrollid: int) -> dict:
        return await self.send_command(
            sn,
            {"cmd": "getuserlock", "enrollid": int(enrollid)},
            expect_ret="getuserlock",
        )

    async def delete_device_user(self, sn: str, enrollid: int, backupnum: int = 13) -> dict:
        return await self.send_command(
            sn,
            {"cmd": "deleteuser", "enrollid": int(enrollid), "backupnum": int(backupnum)},
            expect_ret="deleteuser",
        )

    # ---------- Maintenance Commands ----------

    async def maintenance_action(self, sn: str, action: str) -> dict:
        allowed = {"reboot", "settime", "cleanlog", "cleanlogphoto", "cleanuser", "cleanadmin", "initsys"}
        if action not in allowed:
            return {"ok": False, "error": f"Desteklenmeyen bakim komutu: {action}"}

        if action == "reboot":
            res = await self.send_command(sn, {"cmd": "reboot"}, no_wait=True)
        elif action == "settime":
            res = await self.send_command(sn, {"cmd": "settime", "cloudtime": now_str()}, expect_ret="settime")
        else:
            res = await self.send_command(sn, {"cmd": action}, expect_ret=action)
            if res.get("ok") and action in ("cleanuser", "initsys"):
                self.storage.set_device_synced_version(sn, 0)

        self.storage.record_event(
            sn=sn,
            kind="maintenance",
            detail=f"Bakim komutu: {action} -> ok={res.get('ok')}",
            source="local_panel",
            needs_remote_sync=False,
        )
        return res

    # ---------- Delta User Sync (Single Source of Truth -> SC500D) ----------

    async def sync_device_users(self, sn: str, force_full: bool = False) -> dict:
        """
        Delta-syncs users from local SQLite mirror to SC500D.
        - Never wipes device flash on normal boot.
        - Only pushes users with version > device.synced_version (or all active users if force_full).
        - Advances synced_version per user only after device confirms result=true.
        """
        lock = self._sync_locks.setdefault(sn, asyncio.Lock())
        async with lock:
            return await self._sync_device_users_locked(sn, force_full=force_full)

    async def _sync_device_users_locked(self, sn: str, force_full: bool = False) -> dict:
        session = self.sessions.get(sn)
        if not session:
            return {"ok": False, "error": f"Cihaz bagli degil: {sn}"}

        dev_row = self.storage.get_device(sn)
        since_ver = 0 if force_full or not dev_row else int(dev_row["synced_version"])
        users_to_sync = self.storage.get_users_since_version(since_ver, full_active_only=force_full)

        if not users_to_sync:
            return {"ok": True, "synced": 0, "skipped": True, "synced_version": since_ver}

        self.log_console(
            "SYNC",
            sn,
            f"Baslatiliyor ({'TAM' if force_full else 'DELTA'}): {len(users_to_sync)} kullanici (from v{since_ver})",
        )

        synced_count = 0
        failed_count = 0
        last_ver = since_ver

        for u in users_to_sync:
            uid = int(u["enrollid"])
            ok_user = True

            if u["deleted"]:
                res = await self.send_command(
                    sn,
                    {"cmd": "deleteuser", "enrollid": uid, "backupnum": 13},
                    expect_ret="deleteuser",
                )
                if res.get("ok", False):
                    ok_user = True
                elif res.get("reply") is not None:
                    ok_user = True
                    self.log_console("SYNC", sn, f"Idempotent skip enrollid={uid} (delete): {res.get('reply')}")
                else:
                    ok_user = False
            elif not u["enabled"]:
                res = await self.send_command(
                    sn,
                    {"cmd": "enableuser", "enrollid": uid, "enflag": 0},
                    expect_ret="enableuser",
                )
                if res.get("ok", False):
                    ok_user = True
                elif res.get("reply") is not None:
                    ok_user = True
                    self.log_console("SYNC", sn, f"Idempotent skip enrollid={uid} (disable): {res.get('reply')}")
                else:
                    ok_user = False
            else:
                pushed_any = False
                if u["card_no"]:
                    res = await self.send_command(
                        sn,
                        {
                            "cmd": "setuserinfo",
                            "enrollid": uid,
                            "name": u["name"] or str(uid),
                            "backupnum": 11,
                            "admin": int(u["admin"]),
                            "record": _maybe_int(u["card_no"]),
                        },
                        expect_ret="setuserinfo",
                    )
                    ok_user = ok_user and res.get("ok", False)
                    pushed_any = True
                else:
                    # Idempotent card removal on SC500D flash when card_no is cleared/revoked.
                    del_card_res = await self.send_command(
                        sn,
                        {"cmd": "deleteuser", "enrollid": uid, "backupnum": 11},
                        expect_ret="deleteuser",
                    )
                    if del_card_res.get("reply") is None:
                        ok_user = False

                if u["pin"]:
                    pin_str = str(u["pin"]).strip()
                    pin_record = pin_str if pin_str.startswith("0") else _maybe_int(pin_str)
                    res = await self.send_command(
                        sn,
                        {
                            "cmd": "setuserinfo",
                            "enrollid": uid,
                            "name": u["name"] or str(uid),
                            "backupnum": 10,
                            "admin": int(u["admin"]),
                            "record": pin_record,
                        },
                        expect_ret="setuserinfo",
                    )
                    ok_user = ok_user and res.get("ok", False)
                    pushed_any = True
                else:
                    # Idempotent PIN removal on SC500D flash when pin is cleared.
                    del_pin_res = await self.send_command(
                        sn,
                        {"cmd": "deleteuser", "enrollid": uid, "backupnum": 10},
                        expect_ret="deleteuser",
                    )
                    if del_pin_res.get("reply") is None:
                        ok_user = False

                if u.get("photo_b64"):
                    res = await self.send_command(
                        sn,
                        {
                            "cmd": "setuserinfo",
                            "enrollid": uid,
                            "name": u["name"] or str(uid),
                            "backupnum": 50,
                            "admin": int(u["admin"]),
                            "record": u["photo_b64"],
                        },
                        expect_ret="setuserinfo",
                        timeout=15.0,
                    )
                    ok_user = ok_user and res.get("ok", False)
                    pushed_any = True

                if pushed_any:
                    await self.send_command(
                        sn,
                        {"cmd": "enableuser", "enrollid": uid, "enflag": 1},
                        expect_ret="enableuser",
                    )
                if pushed_any and u["valid_from"] and u["valid_to"]:
                    lock_res = await self.send_command(
                        sn,
                        {
                            "cmd": "setuserlock",
                            "count": 1,
                            "record": [
                                {
                                    "enrollid": uid,
                                    "weekzone": int(u.get("weekzone") or 1),
                                    "group": 0,
                                    "starttime": u["valid_from"],
                                    "endtime": u["valid_to"],
                                }
                            ],
                        },
                        expect_ret="setuserlock",
                    )
                    if not lock_res.get("ok"):
                        if lock_res.get("reply") is None:
                            ok_user = False
                        self.log_console(
                            "WARN",
                            sn,
                            f"setuserlock basarisiz enrollid={uid}: {lock_res.get('error') or lock_res.get('reply')}",
                        )

            if ok_user:
                synced_count += 1
                last_ver = max(last_ver, int(u["version"]))
                self.storage.set_device_synced_version(sn, last_ver)
            else:
                failed_count += 1
                break

        if failed_count == 0 and force_full:
            self.storage.set_device_synced_version(sn, self.storage.get_current_user_version())

        self.storage.record_event(
            sn=sn,
            kind="user_sync",
            detail=f"{'TAM' if force_full else 'DELTA'} senkron: {synced_count} basarili, {failed_count} hata (v{last_ver})",
            source="local_bridge",
            needs_remote_sync=False,
        )
        return {"ok": failed_count == 0, "synced": synced_count, "failed": failed_count, "synced_version": last_ver}

    async def sync_all_connected_devices(self):
        for sn in list(self.sessions.keys()):
            try:
                await self.sync_device_users(sn, force_full=False)
            except Exception as exc:
                self.log_console("ERR", sn, f"Delta sync error: {exc}")

    # ---------- Log Reconciliation (getalllog) ----------

    async def reconcile_logs(
        self,
        sn: str,
        days_back: int = 1,
        from_date: Optional[str] = None,
        to_date: Optional[str] = None,
    ) -> dict:
        session = self.sessions.get(sn)
        if not session:
            return {"ok": False, "error": f"Cihaz bagli degil: {sn}"}

        to_d = to_date or datetime.now().strftime("%Y-%m-%d")
        from_d = from_date or (datetime.now() - timedelta(days=days_back)).strftime("%Y-%m-%d")

        inserted = 0
        total_seen = 0
        first = True

        while True:
            cmd = (
                {"cmd": "getalllog", "stn": True, "from": from_d, "to": to_d}
                if first
                else {"cmd": "getalllog", "stn": False}
            )
            first = False
            res = await self.send_command(sn, cmd, expect_ret="getalllog")
            if not res.get("ok"):
                return {"ok": False, "error": res.get("error", "getalllog failed"), "inserted": inserted}

            reply = res["reply"]
            records = reply.get("record", []) or []
            total_count = int(reply.get("count", 0))
            to_idx = int(reply.get("to", 0))

            for rec in records:
                total_seen += 1
                if self._store_punch_record(sn, rec, source="reconcile"):
                    inserted += 1

            if not records or total_count == 0 or to_idx >= total_count:
                break

            await asyncio.sleep(0.2)

        return {"ok": True, "seen": total_seen, "inserted": inserted, "range": f"{from_d}..{to_d}"}

    async def fetch_new_logs(self, sn: str) -> dict:
        """Downloads only unread/new logs using getnewlog pagination."""
        session = self.sessions.get(sn)
        if not session:
            return {"ok": False, "error": f"Cihaz bagli degil: {sn}"}

        inserted = 0
        total_seen = 0
        first = True

        while True:
            cmd = {"cmd": "getnewlog", "stn": first}
            first = False
            res = await self.send_command(sn, cmd, expect_ret="getnewlog")
            if not res.get("ok"):
                return {"ok": False, "error": res.get("error", "getnewlog failed"), "inserted": inserted}

            reply = res["reply"]
            records = reply.get("record", []) or []
            total_count = int(reply.get("count", 0))
            to_idx = int(reply.get("to", 0))

            for rec in records:
                total_seen += 1
                if self._store_punch_record(sn, rec, source="getnewlog"):
                    inserted += 1

            if not records or total_count == 0 or to_idx >= total_count:
                break

            await asyncio.sleep(0.2)

        return {"ok": True, "seen": total_seen, "inserted": inserted}

    def _store_punch_record(self, sn: str, rec: dict, source: str = "device") -> bool:
        eid = int(rec.get("enrollid", 0) or 0)
        mode = int(rec.get("mode", 0) or 0)
        inout = int(rec.get("inout", 0) or 0)
        ev_code = int(rec.get("event", 0) or 0)
        rec_time = str(rec.get("time", "") or now_str())
        name = str(rec.get("name", "") or "")
        photo_rel = ""

        if rec.get("image"):
            try:
                fname = f"{sn.replace(' ', '_')}_{eid}_{int(time.time()*1000)}.jpg"
                out_path = Path(self.cfg.photos_dir) / fname
                out_path.write_bytes(base64.b64decode(rec["image"]))
                photo_rel = fname
            except Exception:
                pass

        mode_labels = {0: "door_event", 1: "fp", 2: "pin", 3: "card", 8: "face", 13: "qr", 15: "palm"}
        mode_name = mode_labels.get(mode, str(mode))
        kind_map = {2: "pin", 3: "card", 8: "face", 13: "qr_echo", 0: "door_event"}
        ev_kind = kind_map.get(mode, "punch")
        should_sync = mode not in (0, 13)
        u_row = self.storage.get_user_by_id(eid) if eid > 0 else None
        u_code = int(u_row["user_code"]) if (u_row and u_row.get("user_code") is not None) else None
        detail = f"enrollid={eid} ({name or '-'}) mode={mode_name} inout={inout} event={ev_code} time={rec_time}"
        if photo_rel:
            detail += f" [foto:{photo_rel}]"

        was_new, _ = self.storage.record_event(
            sn=sn,
            kind=ev_kind,
            detail=detail,
            event_time=rec_time,
            enrollid=eid,
            user_code=u_code,
            mode=mode,
            inout=inout,
            event_code=ev_code,
            access=1,
            source=source,
            photo_path=photo_rel,
            raw_json=json.dumps({k: v for k, v in rec.items() if k != "image"}, ensure_ascii=False),
            needs_remote_sync=should_sync,
        )
        return was_new

    async def _post_reg_tasks(self, sn: str, devinfo: dict, prev_last_seen: Optional[str] = None):
        await asyncio.sleep(0.5)
        try:
            qr_flag = devinfo.get("use_qrcode") if isinstance(devinfo, dict) else None
            if qr_flag is None and sn in self.sessions:
                info_res = await self.send_command(sn, {"cmd": "getdevinfo"}, expect_ret="getdevinfo")
                if info_res.get("ok") and isinstance(info_res.get("reply"), dict):
                    qr_flag = info_res["reply"].get("use_qrcode")
            if qr_flag is not None:
                if str(qr_flag).strip() != "1":
                    msg = f"{sn}: use_qrcode={qr_flag} (QR okuma calismasi icin cihazda use_qrcode=1 olmalidir)."
                    self.device_warnings[sn] = [msg]
                    self.log_console("WARN", sn, msg)
                else:
                    self.device_warnings.pop(sn, None)

            used_user = devinfo.get("useduser")
            local_active = len(self.storage.list_users(include_deleted=False))
            force_full = used_user == 0 and local_active > 0
            await self.sync_device_users(sn, force_full=force_full)

            if self.cfg.reconcile_on_connect:
                days_back = 1
                if prev_last_seen:
                    try:
                        prev_dt = datetime.strptime(str(prev_last_seen)[:19], "%Y-%m-%d %H:%M:%S")
                        days_back = max(1, min(30, (datetime.now() - prev_dt).days + 1))
                    except ValueError:
                        days_back = 1
                await self.reconcile_logs(sn, days_back=days_back)
        except Exception as exc:
            self.log_console("ERR", sn, f"Post-reg task error: {exc}")

    async def _handle_connection(self, ws):
        remote = ws.remote_address
        peer_ip = f"{remote[0]}:{remote[1]}" if remote else "unknown"
        path = getattr(getattr(ws, "request", None), "path", getattr(ws, "path", "/"))
        sn = f"unknown@{peer_ip}"
        authed_sn: Optional[str] = None
        self.log_console("CONN", sn, f"Connected from {peer_ip} path={path}")

        try:
            async for raw_msg in ws:
                if not isinstance(raw_msg, str):
                    raw_msg = raw_msg.decode("utf-8", errors="replace")

                try:
                    data = json.loads(sanitize_json(raw_msg))
                except Exception as exc:
                    self.log_console("ERR", sn, f"JSON parse error: {exc} | raw={raw_msg[:200]}")
                    continue

                cmd = data.get("cmd")
                ret = data.get("ret")

                if cmd == "reg":
                    raw_reg_sn = str(data.get("sn") or "").strip()
                    if not raw_reg_sn:
                        self.log_console("SEC", sn, f"Bos SN ile reg reddedildi ({peer_ip})")
                        await self._send_raw(ws, sn, {"ret": "reg", "result": False})
                        await ws.close(code=4003, reason="Missing SN")
                        return
                    if authed_sn is not None and raw_reg_sn != authed_sn:
                        self.log_console("SEC", authed_sn, f"Farkli SN ile yeniden reg reddedildi: {raw_reg_sn} ({peer_ip})")
                        self.storage.record_event(
                            sn=authed_sn,
                            kind="security_rejected",
                            detail=f"Yeniden reg SN degisimi reddedildi ({peer_ip})",
                            access=0,
                            source="security",
                            needs_remote_sync=False,
                        )
                        await self._send_raw(ws, authed_sn, {"ret": "reg", "sn": raw_reg_sn, "result": False})
                        await ws.close(code=4003, reason="SN mismatch")
                        return
                    sn = raw_reg_sn
                elif authed_sn is None:
                    self.log_console("SEC", sn, f"reg oncesi yetkisiz WS paketi reddedildi ({peer_ip})")
                    self.storage.record_event(
                        sn=str(data.get("sn") or sn),
                        kind="security_rejected",
                        detail=f"reg oncesi yetkisiz WS paketi reddedildi ({peer_ip})",
                        access=0,
                        source="security",
                        needs_remote_sync=False,
                    )
                    await ws.close(code=4003, reason="Registration required")
                    return
                else:
                    sn = authed_sn

                self.log_console("RX <-", sn, data)

                if sn in self.sessions:
                    self.sessions[sn].last_seen = now_str()

                if cmd == "reg":
                    if not self.is_device_allowed(sn, peer_ip):
                        self.log_console("SEC", sn, f"Yetkisiz cihaz baglantisi reddedildi ({peer_ip})")
                        self.storage.record_event(
                            sn=sn,
                            kind="security_rejected",
                            detail=f"allowed_devices disi baglanti reddedildi ({peer_ip})",
                            access=0,
                            source="security",
                            needs_remote_sync=False,
                        )
                        await self._send_raw(ws, sn, {"ret": "reg", "sn": sn, "result": False})
                        await ws.close(code=4003, reason="Device not allowed")
                        return

                    authed_sn = sn
                    devinfo = data.get("devinfo", {}) or {}
                    session = DeviceSession(
                        sn=sn,
                        ws=ws,
                        ip=peer_ip,
                        path=path,
                        connected_at=now_str(),
                        last_seen=now_str(),
                        devinfo=devinfo,
                    )
                    self.sessions[sn] = session
                    peer_host = str(peer_ip or "").rsplit(":", 1)[0].strip() or str(peer_ip or "")
                    prev_dev = self.storage.get_device(sn)
                    prev_last_seen = (prev_dev or {}).get("last_seen")
                    self.storage.upsert_device(sn, peer_host, online=1, devinfo=devinfo)
                    self.storage.record_event(
                        sn=sn,
                        kind="reg",
                        detail=f"Cihaz baglandi ({peer_ip}, fw={devinfo.get('firmware', '-')})",
                        source="device",
                        needs_remote_sync=False,
                    )
                    await self._send_raw(
                        ws,
                        sn,
                        {
                            "ret": "reg",
                            "sn": sn,
                            "result": True,
                            "cloudtime": now_str(),
                            "nosenduser": True,
                            "nosendlog": 0,
                        },
                    )
                    prev_task = self._post_reg_handles.pop(sn, None)
                    if prev_task and not prev_task.done():
                        prev_task.cancel()
                    self._post_reg_handles[sn] = asyncio.create_task(
                        self._post_reg_tasks(sn, devinfo, prev_last_seen=prev_last_seen)
                    )

                elif cmd == "sendqrcode":
                    qr_value = str(data.get("record", "")).strip()
                    decision = verify_qr(
                        qr_value,
                        self.storage,
                        self.cfg.offline_qr_secret,
                        self.cfg.offline_qr_prefix,
                        legacy_shared_qr_enabled=self.cfg.legacy_shared_qr_enabled,
                        expected_site_code=self.storage.get_setting("remote_site_code", "") or self.cfg.site_code,
                        remote_enabled=self.cfg.remote_enabled,
                    )
                    u_row = self.storage.get_user_by_id(decision.enrollid) if decision.enrollid > 0 else None
                    u_code = int(u_row["user_code"]) if (u_row and u_row.get("user_code") is not None) else None
                    redacted_qr = redact_text(qr_value[:60])
                    self.storage.record_event(
                        sn=sn,
                        kind="qrcode",
                        detail=f"QR='{redacted_qr}' -> {'ACILDI' if decision.access else 'RED'} ({decision.username} / {decision.reason})",
                        enrollid=decision.enrollid,
                        user_code=u_code,
                        mode=13,
                        qr_code="",
                        access=decision.access,
                        source="qr",
                        raw_json="",
                        event_uid=f"qr:{sn}:{uuid.uuid4().hex}",
                        needs_remote_sync=True,
                    )
                    await self._send_raw(
                        ws,
                        sn,
                        {
                            "ret": "sendqrcode",
                            "result": True,
                            "access": decision.access,
                            "enrollid": decision.enrollid,
                            "username": decision.username,
                            "message": decision.message,
                        },
                    )

                elif cmd == "sendlog":
                    records = data.get("record", []) or []
                    for rec in records:
                        self._store_punch_record(sn, rec, source="device")

                    await self._send_raw(
                        ws,
                        sn,
                        {
                            "ret": "sendlog",
                            "result": True,
                            "cloudtime": now_str(),
                            "access": 1,
                        },
                    )

                elif cmd == "senduser":
                    self.storage.record_event(
                        sn=sn,
                        kind="senduser_ignored",
                        detail=f"Cihazdan kullanici bildirimi geldi (enrollid={data.get('enrollid')}, bnum={data.get('backupnum')})",
                        enrollid=int(data.get("enrollid", 0) or 0),
                        source="device",
                        needs_remote_sync=False,
                    )
                    await self._send_raw(
                        ws,
                        sn,
                        {"ret": "senduser", "result": True, "cloudtime": now_str()},
                    )

                elif ret:
                    session = self.sessions.get(sn)
                    if session and session.pending_future and not session.pending_future.done():
                        if session.pending_ret == ret or session.pending_ret is None:
                            session.pending_future.set_result(data)

        except websockets.exceptions.ConnectionClosed as exc:
            self.log_console("DISC", sn, f"Disconnected: code={exc.code} reason={exc.reason}")
        finally:
            cleanup_sn = authed_sn or sn
            current = self.sessions.get(cleanup_sn)
            if current and current.ws is ws:
                prev_task = self._post_reg_handles.pop(cleanup_sn, None)
                if prev_task and not prev_task.done():
                    prev_task.cancel()
                del self.sessions[cleanup_sn]
                self.storage.set_device_online(cleanup_sn, 0)
                self.storage.record_event(
                    sn=cleanup_sn,
                    kind="disc",
                    detail="Cihaz baglantisi kesildi",
                    source="device",
                    needs_remote_sync=False,
                )
