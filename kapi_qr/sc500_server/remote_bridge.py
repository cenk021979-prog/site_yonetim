import asyncio
import inspect
import json
import shutil
import socket
import ssl
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Optional

from card_format import hex_uid_to_sc500_card_no
from config import BridgeConfig
from sc500_ws import SC500WebSocketManager
from storage import BridgeStorage, now_str


def _to_iso_or_none(value: str | None) -> Optional[str]:
    if not value:
        return None
    raw = str(value).strip()
    if not raw:
        return None
    if "T" in raw:
        return raw
    try:
        dt = datetime.strptime(raw[:19], "%Y-%m-%d %H:%M:%S")
        return dt.astimezone().isoformat()
    except ValueError:
        return None


def _utc_iso_to_local_str(value: str | None, default: str) -> str:
    if not value:
        return default
    raw = str(value).strip()
    if not raw:
        return default
    if "T" in raw or raw.endswith("Z") or ("+" in raw[10:]) or ("-" in raw[10:]):
        dt = _parse_iso_utc(raw)
        if dt is not None:
            return dt.astimezone().strftime("%Y-%m-%d %H:%M:%S")
    return raw.replace("T", " ")[:19]


def _parse_iso_utc(value: str | None) -> Optional[datetime]:
    if not value:
        return None
    raw = str(value).strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _strip_ip_port(value: str | None) -> Optional[str]:
    if not value:
        return None
    raw = str(value).strip()
    if not raw:
        return None
    if ":" in raw and raw.count(":") == 1:
        raw = raw.rsplit(":", 1)[0].strip()
    return raw or None


def _detect_bridge_lan_ip(peer_hint: str | None = None) -> Optional[str]:
    hint = _strip_ip_port(peer_hint)
    targets = []
    if hint:
        targets.append(hint)
    targets.extend(["192.168.1.1", "10.0.0.1"])
    for target in targets:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.connect((target, 80))
            ip = sock.getsockname()[0]
            if ip and not ip.startswith("127.") and not ip.startswith("0."):
                return ip
        except OSError:
            continue
        finally:
            sock.close()
    return None


def _compute_clock_skew_sec(device_time_str: str | None) -> Optional[float]:
    if not device_time_str:
        return None
    try:
        dev_dt = datetime.strptime(str(device_time_str).strip()[:19], "%Y-%m-%d %H:%M:%S")
        return round((dev_dt - datetime.now()).total_seconds(), 1)
    except ValueError:
        return None


class RemoteCloudBridge:
    """Connects the Local Server (Windows PC) to the Remote Server (/bridge/v1/*) via:
      1. Unified event batch uploader (oldest-first, idempotent, zero loss on outage)
      2. Unified credentials/cards/devices puller (version cursor -> SQLite -> delta sync)
      3. Periodic heartbeat with per-device online status & clock skew
      4. HTTPS Long-Polling command loop (GET /bridge/v1/commands/wait — zero extra deps)
    """

    def __init__(self, cfg: BridgeConfig, storage: BridgeStorage, sc500_mgr: SC500WebSocketManager):
        self.cfg = cfg
        self.storage = storage
        self.sc500 = sc500_mgr
        self.status = {
            "enabled": cfg.remote_enabled,
            "ws_connected": False,  # Back-compat key: reflects command channel health
            "last_log_sync": None,
            "last_user_pull": None,
            "last_heartbeat": None,
            "last_error": "",
        }
        self._tasks: list[asyncio.Task] = []
        self._stop = False
        self._executed_open_reqs: dict[str, float] = {}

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
            asyncio.create_task(self._heartbeat_loop()),
            asyncio.create_task(self._command_poll_loop()),
        ]
        if self.cfg.api_token:
            self._tasks.append(asyncio.create_task(self._claim_loop()))
        self.sc500.log_console(
            "REMOTE",
            "BRIDGE",
            f"Uzak kopru aktif (F1/F2): {self.cfg.remote_api_base} | long-polling={self.cfg.remote_commands_wait_endpoint}",
        )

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

    def _headers(self) -> dict:
        headers = {
            "Content-Type": "application/json",
            "User-Agent": f"GudeLocalBridge/{self.cfg.app_version}",
            "X-Bridge-Id": self.cfg.bridge_id,
            "X-Site-Id": self.cfg.site_id,
        }
        if self.cfg.api_token:
            headers["Authorization"] = f"Bearer {self.cfg.api_token}"
            headers["X-Bridge-Key"] = self.cfg.api_token
        return headers

    def _build_ssl_context(self) -> ssl.SSLContext:
        cafile = (getattr(self.cfg, "tls_ca_bundle", "") or "").strip() or None
        ctx = ssl.create_default_context(cafile=cafile)
        ctx.verify_mode = ssl.CERT_REQUIRED
        ctx.check_hostname = True
        if bool(getattr(self.cfg, "tls_relax_x509_strict", False)) and hasattr(ssl, "VERIFY_X509_STRICT"):
            ctx.verify_flags &= ~ssl.VERIFY_X509_STRICT
        return ctx

    def _http_request(self, method: str, endpoint: str, body: Optional[dict] = None, timeout: int = 15) -> dict:
        url = self.cfg.remote_api_base.rstrip("/") + "/" + endpoint.lstrip("/")
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        req = urllib.request.Request(url, data=data, headers=self._headers(), method=method)
        with urllib.request.urlopen(req, timeout=timeout, context=self._build_ssl_context()) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return json.loads(raw) if raw.strip() else {"ok": True}

    async def claim_once(self) -> dict:
        claim = await asyncio.to_thread(
            self._http_request,
            "POST",
            self.cfg.remote_claim_endpoint,
            {"app_version": self.cfg.app_version},
            10,
        )
        sc = (claim.get("bridge") or {}).get("site_code")
        if sc is not None and str(sc).strip():
            sc_str = str(sc).strip()
            self.storage.set_setting("remote_site_code", sc_str)
            if not str(self.cfg.site_code or "").strip():
                self.cfg.site_code = sc_str
        return claim

    async def test_connection(self) -> dict:
        result = {"ok": False, "http": {}, "claim": {}}
        base_url = self.cfg.remote_api_base.rstrip("/")
        t0 = time.time()
        try:
            def _do_health():
                req = urllib.request.Request(base_url + "/health", method="GET")
                try:
                    with urllib.request.urlopen(req, timeout=8, context=self._build_ssl_context()) as r:
                        return {"reachable": True, "status": r.status}
                except urllib.error.HTTPError as he:
                    return {"reachable": True, "status": he.code, "note": str(he.reason)}

            hres = await asyncio.to_thread(_do_health)
            hres["ms"] = int((time.time() - t0) * 1000)
            result["http"] = hres
        except Exception as exc:
            result["http"] = {"reachable": False, "error": str(exc), "ms": int((time.time() - t0) * 1000)}

        if self.cfg.api_token:
            t1 = time.time()
            try:
                claim = await self.claim_once()
                result["claim"] = {"ok": bool(claim.get("ok")), "ms": int((time.time() - t1) * 1000)}
            except Exception as exc:
                result["claim"] = {"ok": False, "error": str(exc), "ms": int((time.time() - t1) * 1000)}

        result["ok"] = bool(result["http"].get("reachable"))
        return result

    # ---------- Unified Sync Operations (Single Source of Logic) ----------

    @staticmethod
    def _event_to_remote_dict(e: dict) -> dict:
        return {
            "event_uid": e["event_uid"],
            "sn": e["sn"],
            "kind": e["kind"],
            "event_time": _to_iso_or_none(e.get("event_time")),
            "pc_received_at": _to_iso_or_none(e.get("pc_received_at") or e.get("ts")),
            "enrollid": int(e["enrollid"]) if e.get("enrollid") else None,
            "user_code": int(e["user_code"]) if e.get("user_code") else None,
            "access": 0 if e.get("access") == 0 else 1,
            "source": e.get("source") or "device",
            "detail": e.get("detail") or "",
        }

    async def push_unsynced_events_once(self, limit: int = 50) -> int:
        batch = self.storage.get_unsynced_events(limit=limit)
        if not batch:
            return 0
        payload = {"events": [self._event_to_remote_dict(e) for e in batch]}
        try:
            resp = await asyncio.to_thread(self._http_request, "POST", self.cfg.remote_logs_endpoint, payload, 20)
            if not isinstance(resp, dict) or resp.get("ok") is not True:
                raise RuntimeError(f"Sunucu olayi kabul etmedi: {resp}")
            self.storage.mark_events_synced([e["id"] for e in batch])
            self.status["last_log_sync"] = now_str()
            self.status["last_error"] = ""
            return len(batch)
        except urllib.error.HTTPError as he:
            if he.code in (400, 422):
                err_body = ""
                try:
                    err_body = he.read().decode("utf-8", errors="replace")[:200]
                except Exception:
                    err_body = str(he.reason)
                if len(batch) == 1:
                    self.storage.mark_events_quarantined([batch[0]["id"]], f"HTTP {he.code}: {err_body}")
                    self.sc500.log_console(
                        "WARN",
                        "SYNC",
                        f"Bozuk olay karantinaya alindi (id={batch[0]['id']}, HTTP {he.code})",
                    )
                    return 0
                synced_single = 0
                for item in batch:
                    single_payload = {"events": [self._event_to_remote_dict(item)]}
                    try:
                        sresp = await asyncio.to_thread(
                            self._http_request, "POST", self.cfg.remote_logs_endpoint, single_payload, 20
                        )
                        if not isinstance(sresp, dict) or sresp.get("ok") is not True:
                            raise RuntimeError(f"Sunucu olayi kabul etmedi: {sresp}")
                        self.storage.mark_events_synced([item["id"]])
                        synced_single += 1
                    except urllib.error.HTTPError as she:
                        if she.code in (400, 422):
                            serr = ""
                            try:
                                serr = she.read().decode("utf-8", errors="replace")[:200]
                            except Exception:
                                serr = str(she.reason)
                            self.storage.mark_events_quarantined([item["id"]], f"HTTP {she.code}: {serr}")
                            self.sc500.log_console(
                                "WARN",
                                "SYNC",
                                f"Bozuk olay karantinaya alindi (id={item['id']}, HTTP {she.code})",
                            )
                        else:
                            self.storage.mark_events_sync_failed([item["id"]], str(she))
                            raise
                    except Exception as sexc:
                        self.storage.mark_events_sync_failed([item["id"]], str(sexc))
                        raise
                if synced_single > 0:
                    self.status["last_log_sync"] = now_str()
                self.status["last_error"] = ""
                return synced_single
            self.storage.mark_events_sync_failed([e["id"] for e in batch], str(he))
            raise
        except Exception as exc:
            self.storage.mark_events_sync_failed([e["id"] for e in batch], str(exc))
            raise

    async def pull_credentials_once(self) -> int:
        sync_ep = self.cfg.remote_sync_endpoint or self.cfg.remote_users_endpoint
        total_changed = 0

        try:
            for _page in range(20):
                cursor = self.storage.get_setting("last_remote_user_cursor", "0") or "0"
                endpoint = f"{sync_ep}?since={cursor}"
                resp = await asyncio.to_thread(self._http_request, "GET", endpoint, None, 20)
                if not isinstance(resp, dict) or resp.get("ok") is False:
                    raise RuntimeError(f"credentials/sync basarisiz: {resp}")

                if resp.get("module_disabled") is True:
                    for existing_u in self.storage.list_users(include_deleted=False):
                        self.storage.mark_user_deleted(int(existing_u["enrollid"]))
                        total_changed += 1
                    for dev in self.storage.list_devices():
                        if str(dev.get("local_control_token") or "").strip():
                            self.storage.update_device_bridge_binding(
                                sn=dev["sn"],
                                local_uid=str(dev.get("local_uid") or ""),
                                local_control_token="",
                                door_id=dev.get("door_id"),
                            )
                    self.storage.set_revoked_user_codes([])
                    break

                # Build active & revoked card lookup from single-source access_cards (HEX -> SC500D card_no)
                cards_payload = resp.get("cards")
                card_by_enrollid: dict[int, str] = {}
                inactive_card_enrollids: set[int] = set()
                for c in cards_payload or []:
                    eid = c.get("enrollid")
                    if not eid:
                        continue
                    eid_int = int(eid)
                    if c.get("active") is not True:
                        inactive_card_enrollids.add(eid_int)
                        continue
                    hex_uid = c.get("card_uid")
                    if not hex_uid:
                        continue
                    try:
                        card_by_enrollid[eid_int] = hex_uid_to_sc500_card_no(str(hex_uid), mode=self.cfg.card_uid_format)
                    except ValueError as err:
                        self.sc500.log_console("REMOTE", "CARD", f"Kart formati donusturulemedi (enrollid={eid}): {err}")
                revoked_only_enrollids = inactive_card_enrollids - set(card_by_enrollid.keys())

                enrollments = resp.get("enrollments")
                if enrollments is None:
                    enrollments = resp.get("users", []) or []

                for u in enrollments:
                    eid = int(u["enrollid"])
                    if u.get("deleted") or u.get("enabled") is False:
                        self.storage.mark_user_deleted(eid)
                    else:
                        existing = self.storage.get_user_by_id(eid) or {}
                        default_card = "" if eid in revoked_only_enrollids else str(u.get("card_no", ""))
                        card_no = card_by_enrollid.get(eid, default_card)
                        self.storage.upsert_user(
                            enrollid=eid,
                            name=str(u.get("name", "")),
                            card_no=card_no,
                            pin=str(u.get("pin", "")),
                            admin=int(u.get("admin", 0)),
                            valid_from=_utc_iso_to_local_str(u.get("valid_from"), "2020-01-01 00:00:00"),
                            valid_to=_utc_iso_to_local_str(u.get("valid_to"), "2099-12-31 23:59:59"),
                            enabled=1 if u.get("enabled", True) else 0,
                            totp_secret=str(u["totp_secret"]) if u.get("totp_secret") is not None else None,
                            user_code=int(u["user_code"]) if u.get("user_code") is not None else None,
                            person_id=int(u["person_id"]) if u.get("person_id") is not None else None,
                            max_uses=int(u["max_uses"]) if u.get("max_uses") is not None else 0,
                            weekzone=int(existing.get("weekzone", 1) or 1),
                            apartment=str(existing.get("apartment", "") or ""),
                            phone=str(existing.get("phone", "") or ""),
                            plate_no=str(existing.get("plate_no", "") or ""),
                            role_label=str(existing.get("role_label", "Sakin") or "Sakin"),
                            notes=str(existing.get("notes", "") or ""),
                            qr_enabled=int(existing.get("qr_enabled", 1) if existing.get("qr_enabled") is not None else 1),
                        )
                    total_changed += 1

                # Apply active cards for existing users even when enrollments list is empty (card-only change)
                for eid, card_no in card_by_enrollid.items():
                    existing = self.storage.get_user_by_id(eid)
                    if existing and not existing.get("deleted") and existing.get("card_no") != card_no:
                        self.storage.upsert_user(
                            enrollid=eid,
                            name=existing.get("name", ""),
                            card_no=card_no,
                            pin=existing.get("pin", ""),
                            admin=int(existing.get("admin", 0)),
                            valid_from=existing.get("valid_from", "2020-01-01 00:00:00"),
                            valid_to=existing.get("valid_to", "2099-12-31 23:59:59"),
                            enabled=int(existing.get("enabled", 1)),
                            weekzone=int(existing.get("weekzone", 1) or 1),
                            apartment=str(existing.get("apartment", "") or ""),
                            phone=str(existing.get("phone", "") or ""),
                            plate_no=str(existing.get("plate_no", "") or ""),
                            role_label=str(existing.get("role_label", "Sakin") or "Sakin"),
                            notes=str(existing.get("notes", "") or ""),
                            qr_enabled=int(existing.get("qr_enabled", 1) if existing.get("qr_enabled") is not None else 1),
                        )
                        total_changed += 1

                # Clear revoked cards from SQLite so SC500D receives deleteuser(backupnum=11)
                for eid in revoked_only_enrollids:
                    existing = self.storage.get_user_by_id(eid)
                    if existing and not existing.get("deleted") and str(existing.get("card_no") or "").strip():
                        self.storage.upsert_user(
                            enrollid=eid,
                            name=existing.get("name", ""),
                            card_no="",
                            pin=existing.get("pin", ""),
                            admin=int(existing.get("admin", 0)),
                            valid_from=existing.get("valid_from", "2020-01-01 00:00:00"),
                            valid_to=existing.get("valid_to", "2099-12-31 23:59:59"),
                            enabled=int(existing.get("enabled", 1)),
                            weekzone=int(existing.get("weekzone", 1) or 1),
                            apartment=str(existing.get("apartment", "") or ""),
                            phone=str(existing.get("phone", "") or ""),
                            plate_no=str(existing.get("plate_no", "") or ""),
                            role_label=str(existing.get("role_label", "Sakin") or "Sakin"),
                            notes=str(existing.get("notes", "") or ""),
                            qr_enabled=int(existing.get("qr_enabled", 1) if existing.get("qr_enabled") is not None else 1),
                        )
                        total_changed += 1

                if isinstance(resp.get("devices"), list):
                    active_sns: set[str] = set()
                    for d in resp.get("devices") or []:
                        sn = str(d.get("device_sn") or "").strip()
                        if not sn:
                            continue
                        if d.get("is_active") is False:
                            self.storage.update_device_bridge_binding(
                                sn=sn,
                                local_uid=str(d.get("local_uid") or ""),
                                local_control_token="",
                                door_id=int(d["door_id"]) if d.get("door_id") is not None else None,
                            )
                        else:
                            active_sns.add(sn)
                            self.storage.update_device_bridge_binding(
                                sn=sn,
                                local_uid=str(d.get("local_uid") or ""),
                                local_control_token=str(d.get("local_control_token") or ""),
                                door_id=int(d["door_id"]) if d.get("door_id") is not None else None,
                            )
                    for dev in self.storage.list_devices():
                        if dev["sn"] not in active_sns and str(dev.get("local_control_token") or "").strip():
                            self.storage.update_device_bridge_binding(
                                sn=dev["sn"],
                                local_uid=str(dev.get("local_uid") or ""),
                                local_control_token="",
                                door_id=dev.get("door_id"),
                            )

                if "revoked_users" in resp and isinstance(resp.get("revoked_users"), list):
                    self.storage.set_revoked_user_codes(resp["revoked_users"])

                new_cursor = str(resp.get("cursor")) if resp.get("cursor") is not None and str(resp.get("cursor")) != "" else cursor
                if new_cursor != cursor:
                    self.storage.set_setting("last_remote_user_cursor", new_cursor)

                if resp.get("has_more") is not True or new_cursor == cursor:
                    break

            self.status["last_user_pull"] = now_str()
            self.status["last_error"] = ""
        finally:
            if total_changed > 0:
                await self.sc500.sync_all_connected_devices()
        return total_changed

    async def send_heartbeat_once(self) -> dict:
        disk_free_mb = None
        try:
            usage = shutil.disk_usage(self.storage.db_path.parent)
            disk_free_mb = int(usage.free // (1024 * 1024))
        except OSError:
            pass

        devices_payload = []
        for dev in self.storage.list_devices():
            devinfo = dev.get("devinfo") or {}
            is_online = dev["sn"] in self.sc500.sessions
            bridge_lan_ip = _detect_bridge_lan_ip(dev.get("last_ip"))
            devices_payload.append(
                {
                    "sn": dev["sn"],
                    "online": is_online,
                    "local_ip": bridge_lan_ip,
                    "clock_skew_sec": _compute_clock_skew_sec(devinfo.get("time")),
                }
            )

        payload = {
            "app_version": self.cfg.app_version,
            "pending_logs": self.storage.count_unsynced_events(),
            "disk_free_mb": disk_free_mb,
            "devices": devices_payload,
        }
        resp = await asyncio.to_thread(self._http_request, "POST", self.cfg.remote_heartbeat_endpoint, payload, 15)
        self.status["last_heartbeat"] = now_str()
        self.status["last_error"] = ""
        return resp

    async def sync_once_now(self) -> dict:
        if not self.cfg.remote_enabled:
            return {"ok": False, "error": "Uzak sunucu baglantisi pasif. Once aktif edin."}
        out = {"ok": True, "logs_sent": 0, "users_updated": 0, "errors": []}
        try:
            out["logs_sent"] = await self.push_unsynced_events_once(limit=50)
        except Exception as exc:
            out["ok"] = False
            out["errors"].append(f"log_sync: {exc}")

        try:
            out["users_updated"] = await self.pull_credentials_once()
        except Exception as exc:
            out["ok"] = False
            out["errors"].append(f"user_pull: {exc}")
        return out

    # ---------- Command Execution (HTTPS Long-Polling) ----------

    async def _execute_command(self, cmd: dict) -> tuple[str, dict]:
        action = str(cmd.get("action") or "").strip().lower()
        expires_at = _parse_iso_utc(cmd.get("expires_at"))
        if expires_at is not None and datetime.now(timezone.utc) > expires_at:
            return "failed", {"ok": False, "code": "COMMAND_EXPIRED", "error": "Komut suresi doldu; role tetiklenmedi."}

        if action == "ping":
            return "done", {"ok": True, "devices": list(self.sc500.sessions.keys())}

        if action == "sync_now":
            res = await self.sync_once_now()
            return ("done" if res.get("ok") else "failed"), res

        if action == "open_door":
            sn = str(cmd.get("device_sn") or "").strip()
            payload = cmd.get("payload") or {}
            if not sn and len(self.sc500.sessions) == 1:
                sn = next(iter(self.sc500.sessions.keys()))
            req_id = str(cmd.get("request_id") or "").strip()
            now_mono = time.monotonic()
            expired_keys = [k for k, ts in self._executed_open_reqs.items() if now_mono - ts > 120.0]
            for k in expired_keys:
                self._executed_open_reqs.pop(k, None)
            if req_id and req_id in self._executed_open_reqs:
                return "done", {"ok": True, "duplicate": True, "request_id": req_id}
            kwargs = {
                "door_num": int(payload.get("door_num", 1)),
                "source": "remote_bridge",
                "reason": str(payload.get("reason", "")),
            }
            try:
                params = inspect.signature(self.sc500.open_door).parameters
                if req_id and ("request_id" in params or any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())):
                    kwargs["request_id"] = req_id
            except (TypeError, ValueError):
                pass
            res = await self.sc500.open_door(sn, **kwargs)
            if res.get("ok") and req_id:
                if len(self._executed_open_reqs) >= 200:
                    oldest_key = min(self._executed_open_reqs, key=self._executed_open_reqs.get)
                    self._executed_open_reqs.pop(oldest_key, None)
                self._executed_open_reqs[req_id] = now_mono
            return ("done" if res.get("ok") else "failed"), res

        return "failed", {"ok": False, "code": "UNKNOWN_ACTION", "error": f"Bilinmeyen komut: {action}"}

    async def _report_command_result(self, cmd_id: int, status: str, result: dict):
        ep = self.cfg.remote_command_result_endpoint.format(id=int(cmd_id))
        await asyncio.to_thread(self._http_request, "POST", ep, {"status": status, "result": result}, 15)

    async def poll_commands_once(self, timeout_sec: Optional[int] = None) -> int:
        tsec = max(1, min(int(timeout_sec or self.cfg.command_wait_timeout_sec), 25))
        ep = f"{self.cfg.remote_commands_wait_endpoint}?timeout={tsec}"
        resp = await asyncio.to_thread(self._http_request, "GET", ep, None, tsec + 10)
        self.status["ws_connected"] = True
        self.status["last_error"] = ""
        commands = resp.get("commands") or []
        for cmd in commands:
            cmd_id = cmd.get("id")
            if cmd_id is None:
                continue
            status, result = await self._execute_command(cmd)
            try:
                await self._report_command_result(int(cmd_id), status, result)
            except Exception as exc:
                self.sc500.log_console("REMOTE", "CMD", f"Komut sonucu bildirilemedi (id={cmd_id}): {exc}")
        return len(commands)

    # ---------- Background Loops ----------

    async def _log_sync_loop(self):
        backoff = self.cfg.log_sync_interval_sec
        while not self._stop:
            try:
                sent = await self.push_unsynced_events_once(limit=50)
                if sent > 0:
                    self.sc500.log_console("REMOTE", "SYNC", f"{sent} log uzak sunucuya aktarildi.")
                    backoff = self.cfg.log_sync_interval_sec
                else:
                    await asyncio.sleep(self.cfg.log_sync_interval_sec)
            except asyncio.CancelledError:
                break
            except Exception as exc:
                self.status["last_error"] = f"log_sync: {exc}"
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 60)

    async def _user_pull_loop(self):
        backoff = self.cfg.user_pull_interval_sec
        while not self._stop:
            try:
                await self.pull_credentials_once()
                backoff = self.cfg.user_pull_interval_sec
                await asyncio.sleep(self.cfg.user_pull_interval_sec)
            except asyncio.CancelledError:
                break
            except Exception as exc:
                self.status["last_error"] = f"user_pull: {exc}"
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 120)

    async def _heartbeat_loop(self):
        backoff = self.cfg.heartbeat_interval_sec
        while not self._stop:
            try:
                await self.send_heartbeat_once()
                backoff = self.cfg.heartbeat_interval_sec
                await asyncio.sleep(self.cfg.heartbeat_interval_sec)
            except asyncio.CancelledError:
                break
            except Exception as exc:
                self.status["last_error"] = f"heartbeat: {exc}"
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 120)

    async def _claim_loop(self):
        backoff = 10
        while not self._stop:
            try:
                claim = await self.claim_once()
                if isinstance(claim, dict) and claim.get("ok") is True:
                    self.sc500.log_console("REMOTE", "CLAIM", "Kopru kimligi uzak sunucuda dogrulandi (claim).")
                    return
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 60)
            except asyncio.CancelledError:
                break
            except Exception as exc:
                self.status["last_error"] = f"claim: {exc}"
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 60)

    async def _command_poll_loop(self):
        backoff = 5
        while not self._stop:
            try:
                await self.poll_commands_once()
                backoff = 5
            except asyncio.CancelledError:
                break
            except Exception as exc:
                self.status["ws_connected"] = False
                self.status["last_error"] = f"command_poll: {exc}"
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 60)
