import asyncio
import json
import time
import urllib.error
import urllib.request
from typing import Optional

import websockets

from config import BridgeConfig
from sc500_ws import SC500WebSocketManager
from storage import BridgeStorage, now_str


class RemoteCloudBridge:
    """
    Connects the Local Server (Windows PC in security booth) to the Remote Server
    (api.gudeteknoloji.com.tr) using:
      1. Outbound Log Sync Worker (batched POST with exponential backoff; zero loss when internet drops)
      2. Outbound User/QR Pull Worker (fetches user/card/QR updates -> SQLite -> delta-sync to SC500D)
      3. Persistent Outbound WSS Tunnel (receives instant mobile app / ANPR open_door commands with NO port forwarding)
    """

    def __init__(self, cfg: BridgeConfig, storage: BridgeStorage, sc500_mgr: SC500WebSocketManager):
        self.cfg = cfg
        self.storage = storage
        self.sc500 = sc500_mgr
        self.status = {
            "enabled": cfg.remote_enabled,
            "ws_connected": False,
            "last_log_sync": None,
            "last_user_pull": None,
            "last_error": "",
        }
        self._tasks: list[asyncio.Task] = []
        self._stop = False

    def start(self):
        self.status["enabled"] = self.cfg.remote_enabled
        if not self.cfg.remote_enabled:
            self.status["ws_connected"] = False
            self.status["last_error"] = ""
            self.sc500.log_console(
                "REMOTE",
                "BRIDGE",
                "Uzak sunucu senkronizasyonu pasif (config.json -> remote_enabled=false). Yerel offline-first modda calisiyor.",
            )
            return
        self._stop = False
        self._tasks = [
            asyncio.create_task(self._log_sync_loop()),
            asyncio.create_task(self._user_pull_loop()),
            asyncio.create_task(self._wss_tunnel_loop()),
        ]
        self.sc500.log_console("REMOTE", "BRIDGE", f"Uzak kopru aktif: {self.cfg.remote_api_base} | {self.cfg.remote_ws_url}")

    async def stop(self):
        self._stop = True
        self.status["ws_connected"] = False
        for t in self._tasks:
            t.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()

    async def reload(self):
        await self.stop()
        self.start()

    async def test_connection(self) -> dict:
        """Checks HTTP reachability of remote_api_base and optional WSS handshake."""
        result = {"ok": False, "http": {}, "ws": {}}
        base_url = self.cfg.remote_api_base.rstrip("/")
        t0 = time.time()
        try:
            headers = {"User-Agent": f"GudeLocalBridge/{self.cfg.bridge_id}"}
            if self.cfg.api_token:
                headers["Authorization"] = f"Bearer {self.cfg.api_token}"
            req = urllib.request.Request(base_url, headers=headers, method="GET")
            def _do_http():
                try:
                    with urllib.request.urlopen(req, timeout=8) as r:
                        return {"reachable": True, "status": r.status}
                except urllib.error.HTTPError as he:
                    return {"reachable": True, "status": he.code, "note": str(he.reason)}
            hres = await asyncio.to_thread(_do_http)
            hres["ms"] = int((time.time() - t0) * 1000)
            result["http"] = hres
        except Exception as exc:
            result["http"] = {"reachable": False, "error": str(exc), "ms": int((time.time() - t0) * 1000)}

        t1 = time.time()
        try:
            extra_headers = {"X-Site-Id": self.cfg.site_id, "X-Bridge-Id": self.cfg.bridge_id}
            if self.cfg.api_token:
                extra_headers["Authorization"] = f"Bearer {self.cfg.api_token}"
            async with websockets.connect(
                self.cfg.remote_ws_url,
                additional_headers=extra_headers,
                open_timeout=6,
            ):
                result["ws"] = {"reachable": True, "ms": int((time.time() - t1) * 1000)}
        except Exception as exc:
            result["ws"] = {"reachable": False, "error": str(exc), "ms": int((time.time() - t1) * 1000)}

        result["ok"] = bool(result["http"].get("reachable"))
        return result

    async def sync_once_now(self) -> dict:
        if not self.cfg.remote_enabled:
            return {"ok": False, "error": "Uzak sunucu baglantisi pasif. Once aktif edin."}
        out = {"ok": True, "logs_sent": 0, "users_updated": 0, "errors": []}
        try:
            batch = self.storage.get_unsynced_events(limit=50)
            if batch:
                payload = {
                    "site_id": self.cfg.site_id,
                    "bridge_id": self.cfg.bridge_id,
                    "events": [
                        {
                            "event_uid": e["event_uid"],
                            "sn": e["sn"],
                            "kind": e["kind"],
                            "event_time": e["event_time"],
                            "enrollid": e["enrollid"],
                            "mode": e["mode"],
                            "inout": e["inout"],
                            "event_code": e["event_code"],
                            "qr_code": e["qr_code"],
                            "access": e["access"],
                            "source": e["source"],
                            "detail": e["detail"],
                        }
                        for e in batch
                    ],
                }
                await asyncio.to_thread(self._http_request, "POST", self.cfg.remote_logs_endpoint, payload)
                self.storage.mark_events_synced([e["id"] for e in batch])
                self.status["last_log_sync"] = now_str()
                out["logs_sent"] = len(batch)
        except Exception as exc:
            out["ok"] = False
            out["errors"].append(f"log_sync: {exc}")

        try:
            cursor = self.storage.get_setting("last_remote_user_cursor", "")
            endpoint = f"{self.cfg.remote_users_endpoint}?site_id={self.cfg.site_id}&since={cursor}"
            resp = await asyncio.to_thread(self._http_request, "GET", endpoint)
            cnt = 0
            for u in resp.get("users", []) or []:
                if u.get("deleted"):
                    self.storage.mark_user_deleted(int(u["enrollid"]))
                else:
                    self.storage.upsert_user(
                        enrollid=int(u["enrollid"]),
                        name=str(u.get("name", "")),
                        card_no=str(u.get("card_no", "")),
                        pin=str(u.get("pin", "")),
                        admin=int(u.get("admin", 0)),
                        valid_from=str(u.get("valid_from", "2020-01-01 00:00:00")),
                        valid_to=str(u.get("valid_to", "2099-12-31 23:59:59")),
                        enabled=1 if u.get("enabled", True) else 0,
                        apartment=str(u.get("apartment", "")),
                        phone=str(u.get("phone", "")),
                        plate_no=str(u.get("plate_no", "")),
                        role_label=str(u.get("role_label", "Sakin")),
                        notes=str(u.get("notes", "")),
                    )
                cnt += 1
            if resp.get("cursor"):
                self.storage.set_setting("last_remote_user_cursor", str(resp["cursor"]))
            self.status["last_user_pull"] = now_str()
            out["users_updated"] = cnt
            if cnt > 0:
                await self.sc500.sync_all_connected_devices()
        except Exception as exc:
            out["ok"] = False
            out["errors"].append(f"user_pull: {exc}")

        return out

    def _http_request(self, method: str, endpoint: str, body: Optional[dict] = None) -> dict:
        url = self.cfg.remote_api_base.rstrip("/") + "/" + endpoint.lstrip("/")
        headers = {
            "Content-Type": "application/json",
            "User-Agent": f"GudeLocalBridge/{self.cfg.bridge_id}",
            "X-Site-Id": self.cfg.site_id,
            "X-Bridge-Id": self.cfg.bridge_id,
        }
        if self.cfg.api_token:
            headers["Authorization"] = f"Bearer {self.cfg.api_token}"

        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return json.loads(raw) if raw.strip() else {"ok": True}

    async def _log_sync_loop(self):
        backoff = self.cfg.log_sync_interval_sec
        while not self._stop:
            try:
                batch = self.storage.get_unsynced_events(limit=50)
                if batch:
                    payload = {
                        "site_id": self.cfg.site_id,
                        "bridge_id": self.cfg.bridge_id,
                        "events": [
                            {
                                "event_uid": e["event_uid"],
                                "sn": e["sn"],
                                "kind": e["kind"],
                                "event_time": e["event_time"],
                                "enrollid": e["enrollid"],
                                "mode": e["mode"],
                                "inout": e["inout"],
                                "event_code": e["event_code"],
                                "qr_code": e["qr_code"],
                                "access": e["access"],
                                "source": e["source"],
                                "detail": e["detail"],
                            }
                            for e in batch
                        ],
                    }
                    await asyncio.to_thread(self._http_request, "POST", self.cfg.remote_logs_endpoint, payload)
                    self.storage.mark_events_synced([e["id"] for e in batch])
                    self.status["last_log_sync"] = now_str()
                    self.status["last_error"] = ""
                    backoff = self.cfg.log_sync_interval_sec
                    self.sc500.log_console("REMOTE", "SYNC", f"{len(batch)} log uzak sunucuya aktarildi.")
                else:
                    await asyncio.sleep(self.cfg.log_sync_interval_sec)
            except asyncio.CancelledError:
                break
            except Exception as exc:
                err = str(exc)
                self.status["last_error"] = f"log_sync: {err}"
                if "batch" in locals() and batch:
                    self.storage.mark_events_sync_failed([e["id"] for e in batch], err)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 60)

    async def _user_pull_loop(self):
        backoff = self.cfg.user_pull_interval_sec
        while not self._stop:
            try:
                cursor = self.storage.get_setting("last_remote_user_cursor", "")
                endpoint = f"{self.cfg.remote_users_endpoint}?site_id={self.cfg.site_id}&since={cursor}"
                resp = await asyncio.to_thread(self._http_request, "GET", endpoint)
                changed = False
                for u in resp.get("users", []) or []:
                    if u.get("deleted"):
                        self.storage.mark_user_deleted(int(u["enrollid"]))
                    else:
                        self.storage.upsert_user(
                            enrollid=int(u["enrollid"]),
                            name=str(u.get("name", "")),
                            card_no=str(u.get("card_no", "")),
                            pin=str(u.get("pin", "")),
                            admin=int(u.get("admin", 0)),
                            valid_from=str(u.get("valid_from", "2020-01-01 00:00:00")),
                            valid_to=str(u.get("valid_to", "2099-12-31 23:59:59")),
                            enabled=1 if u.get("enabled", True) else 0,
                        )
                    changed = True

                for q in resp.get("qrcodes", []) or []:
                    if q.get("deleted"):
                        self.storage.delete_qrcode(str(q["code"]))
                    else:
                        self.storage.upsert_qrcode(
                            code=str(q["code"]),
                            username=str(q.get("username", "Misafir")),
                            enrollid=int(q.get("enrollid", 1)),
                            message=str(q.get("message", "Hosgeldiniz")),
                            valid_from=str(q.get("valid_from", "2020-01-01 00:00:00")),
                            valid_to=str(q.get("valid_to", "2099-12-31 23:59:59")),
                            max_uses=int(q.get("max_uses", 0)),
                            active=1 if q.get("active", True) else 0,
                        )

                if resp.get("cursor"):
                    self.storage.set_setting("last_remote_user_cursor", str(resp["cursor"]))

                self.status["last_user_pull"] = now_str()
                self.status["last_error"] = ""
                backoff = self.cfg.user_pull_interval_sec

                if changed:
                    await self.sc500.sync_all_connected_devices()

                await asyncio.sleep(self.cfg.user_pull_interval_sec)
            except asyncio.CancelledError:
                break
            except Exception as exc:
                self.status["last_error"] = f"user_pull: {exc}"
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 120)

    async def _wss_tunnel_loop(self):
        backoff = 5
        while not self._stop:
            try:
                extra_headers = {
                    "X-Site-Id": self.cfg.site_id,
                    "X-Bridge-Id": self.cfg.bridge_id,
                }
                if self.cfg.api_token:
                    extra_headers["Authorization"] = f"Bearer {self.cfg.api_token}"

                async with websockets.connect(
                    self.cfg.remote_ws_url,
                    additional_headers=extra_headers,
                    ping_interval=30,
                    ping_timeout=20,
                ) as ws:
                    self.status["ws_connected"] = True
                    self.status["last_error"] = ""
                    backoff = 5
                    self.sc500.log_console("REMOTE", "WSS", f"Uzak tunel baglandi: {self.cfg.remote_ws_url}")

                    # Announce online devices to remote server
                    await ws.send(
                        json.dumps(
                            {
                                "type": "bridge_hello",
                                "site_id": self.cfg.site_id,
                                "bridge_id": self.cfg.bridge_id,
                                "devices": list(self.sc500.sessions.keys()),
                            }
                        )
                    )

                    async for raw in ws:
                        msg = json.loads(raw)
                        action = msg.get("action") or msg.get("cmd")
                        req_id = msg.get("request_id")
                        reply = {"type": "command_ack", "request_id": req_id, "ok": False}

                        if action == "open_door":
                            sn = str(msg.get("sn") or msg.get("device_id") or "")
                            door_num = int(msg.get("door_num", 1))
                            source = str(msg.get("source", "remote_bridge"))
                            reason = str(msg.get("reason", ""))
                            if not sn and len(self.sc500.sessions) == 1:
                                sn = next(iter(self.sc500.sessions.keys()))
                            res = await self.sc500.open_door(sn, door_num=door_num, source=source, reason=reason)
                            reply.update(res)

                        elif action == "sync_users":
                            sn = str(msg.get("sn") or "")
                            force_full = bool(msg.get("force_full", False))
                            if sn:
                                res = await self.sc500.sync_device_users(sn, force_full=force_full)
                                reply.update(res)
                            else:
                                await self.sc500.sync_all_connected_devices()
                                reply["ok"] = True

                        elif action == "upsert_user":
                            self.storage.upsert_user(
                                enrollid=int(msg["enrollid"]),
                                name=str(msg.get("name", "")),
                                card_no=str(msg.get("card_no", "")),
                                pin=str(msg.get("pin", "")),
                                admin=int(msg.get("admin", 0)),
                                valid_from=str(msg.get("valid_from", "2020-01-01 00:00:00")),
                                valid_to=str(msg.get("valid_to", "2099-12-31 23:59:59")),
                                enabled=1 if msg.get("enabled", True) else 0,
                            )
                            await self.sc500.sync_all_connected_devices()
                            reply["ok"] = True

                        elif action == "delete_user":
                            self.storage.mark_user_deleted(int(msg["enrollid"]))
                            await self.sc500.sync_all_connected_devices()
                            reply["ok"] = True

                        elif action == "ping":
                            reply["ok"] = True
                            reply["devices"] = list(self.sc500.sessions.keys())

                        await ws.send(json.dumps(reply, ensure_ascii=False))

            except asyncio.CancelledError:
                break
            except Exception as exc:
                self.status["ws_connected"] = False
                self.status["last_error"] = f"wss_tunnel: {exc}"
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 60)
