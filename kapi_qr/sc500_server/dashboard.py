import asyncio
import base64
import csv
import hmac
import io
import json
import mimetypes
import queue
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import segno

from config import BridgeConfig, save_config
from log_redact import mask_card, mask_secret_preview, redact_text
from qr_auth import _PLACEHOLDER_QR_SECRETS, generate_gq1_qr, generate_signed_offline_qr, generate_totp_qr
from remote_bridge import RemoteCloudBridge
from sc500_ws import SC500WebSocketManager
from storage import BridgeStorage, now_str

STATIC_DIR = Path(__file__).resolve().parent / "static"
INDEX_PATH = STATIC_DIR / "index.html"


class DashboardServer:
    def __init__(
        self,
        cfg: BridgeConfig,
        storage: BridgeStorage,
        sc500_mgr: SC500WebSocketManager,
        remote_bridge: RemoteCloudBridge,
    ):
        self.cfg = cfg
        self.storage = storage
        self.sc500 = sc500_mgr
        self.remote = remote_bridge
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._sse_lock = threading.Lock()
        self._sse_subscribers: set[queue.Queue] = set()
        self.storage.on_event = self._broadcast_sse_event

    def _broadcast_sse_event(self, ev: dict):
        with self._sse_lock:
            subs = list(self._sse_subscribers)
        for q in subs:
            try:
                q.put_nowait(ev)
            except queue.Full:
                pass

    @staticmethod
    def _serialize_user(u: dict, stats: dict | None = None) -> dict:
        out = dict(u)
        out["has_photo"] = bool(out.pop("photo_b64", ""))
        raw_secret = str(out.pop("totp_secret", "") or "").strip()
        out["has_totp_secret"] = bool(raw_secret)
        raw_pin = str(out.pop("pin", "") or "").strip()
        out["has_pin"] = bool(raw_pin)
        raw_card = str(out.get("card_no") or "").strip()
        out["has_card"] = bool(raw_card)
        out["card_no"] = mask_card(raw_card) if raw_card else ""
        out["enabled"] = bool(out.get("enabled", 1))
        out["deleted"] = bool(out.get("deleted", 0))
        out["qr_enabled"] = bool(out.get("qr_enabled", 1))
        if stats is not None:
            out["access_count"] = int(stats.get("count", 0))
            out["last_access_at"] = str(stats.get("last_at", "") or "")
        return out

    @staticmethod
    def _serialize_device(d: dict) -> dict:
        out = dict(d)
        raw_tok = str(out.pop("local_control_token", "") or "").strip()
        out["has_local_token"] = bool(raw_tok)
        return out

    def _run_coro(self, coro, timeout: float = 30.0):
        fut = asyncio.run_coroutine_threadsafe(coro, self.sc500.loop)
        return fut.result(timeout=timeout)

    def _resolve_sn(self, sn: str) -> str:
        s = (sn or "").strip()
        if s:
            return s
        if len(self.sc500.sessions) == 1:
            return next(iter(self.sc500.sessions.keys()))
        return ""

    def _security_warnings(self) -> list[str]:
        warnings = []
        if not (self.cfg.local_api_key or "").strip():
            warnings.append("local_api_key tanimli degil; panel yalniz 127.0.0.1 uzerinden erisilebilir.")
        if not (getattr(self.cfg, "allowed_devices", None) or []):
            warnings.append("allowed_devices listesi bos; tum SC500D seri numaralari kabul ediliyor.")
        if not self.cfg.remote_enabled and self.storage.get_setting("allow_all_qr", "0") == "1":
            warnings.append("DIKKAT: allow_all_qr acik — herhangi bir QR kod kapiyi acabilir.")
        for dev_warns in getattr(self.sc500, "device_warnings", {}).values():
            for w in dev_warns:
                warnings.append(w)
        return warnings

    def _generate_user_totp(self, enrollid: int, user: dict | None = None) -> dict:
        u = user if user is not None else self.storage.get_user_by_id(enrollid)
        site_code = (
            self.storage.get_setting("remote_site_code", "")
            or str(self.cfg.site_code or "")
            or str(self.cfg.site_id or "")
        ).strip()
        secret = str((u or {}).get("totp_secret") or "").strip()
        if u and not u.get("deleted") and secret and site_code.isdigit():
            return {
                **generate_gq1_qr(int(site_code), enrollid, secret, period=30),
                "format": "GQ1",
            }
        raw_secret = str(self.cfg.offline_qr_secret or "").strip()
        if (
            not self.cfg.remote_enabled
            and bool(getattr(self.cfg, "legacy_shared_qr_enabled", False))
            and raw_secret not in _PLACEHOLDER_QR_SECRETS
        ):
            return {
                **generate_totp_qr(enrollid, self.cfg.offline_qr_secret, self.cfg.offline_qr_prefix, period=30),
                "format": "LEGACY",
            }
        return {
            "qr": "",
            "expires_in": 0,
            "period": 30,
            "format": "UNAVAILABLE",
        }

    def start(self):
        parent = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                pass

            def _add_cors_headers(self):
                raw_cfg = str(parent.cfg.cors_allowed_origins or "").strip()
                if raw_cfg == "*":
                    self.send_header("Access-Control-Allow-Origin", "*")
                elif raw_cfg:
                    allowed = {item.strip() for item in raw_cfg.split(",") if item.strip()}
                    req_origin = (self.headers.get("Origin") or "").strip()
                    if req_origin and req_origin in allowed:
                        self.send_header("Access-Control-Allow-Origin", req_origin)
                        self.send_header("Vary", "Origin")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, PATCH, DELETE, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, X-Api-Key, Accept")
                self.send_header("Access-Control-Max-Age", "86400")

            def _check_api_auth(self, parsed_qs: dict) -> bool:
                required = (parent.cfg.local_api_key or "").strip()
                if not required:
                    return True
                auth = self.headers.get("Authorization", "")
                if auth.startswith("Bearer ") and hmac.compare_digest(auth[7:].strip(), required):
                    return True
                x_key = self.headers.get("X-Api-Key", "").strip()
                if x_key and hmac.compare_digest(x_key, required):
                    return True
                q_key = (parsed_qs.get("api_key") or [""])[0].strip()
                if q_key and hmac.compare_digest(q_key, required):
                    return True
                self._send_json(401, {"ok": False, "error": "Unauthorized: invalid API key", "code": "UNAUTHORIZED"})
                return False

            def send_error(self, code, message=None, explain=None):
                if (self.path or "").startswith("/api/"):
                    self._send_json(code, {"ok": False, "error": message or "HTTP Error", "code": f"HTTP_{code}"})
                else:
                    super().send_error(code, message, explain)

            def do_OPTIONS(self):
                self.send_response(204)
                self._add_cors_headers()
                self.send_header("Content-Length", "0")
                self.end_headers()

            def do_PUT(self):
                self.do_POST()

            def do_PATCH(self):
                self.do_POST()

            def _send_bytes(self, code: int, body: bytes, content_type: str, extra_headers: dict | None = None):
                self.send_response(code)
                self._add_cors_headers()
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
                self.send_header("Connection", "close")
                if extra_headers:
                    for k, v in extra_headers.items():
                        self.send_header(k, v)
                self.end_headers()
                self.wfile.write(body)

            def _send_json(self, code: int, obj: dict):
                body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                self._send_bytes(code, body, "application/json; charset=utf-8")

            def _check_origin(self) -> bool:
                req_origin = (self.headers.get("Origin") or "").strip()
                if not req_origin:
                    return True
                parsed_orig = urlparse(req_origin)
                orig_netloc = (parsed_orig.netloc or "").strip().lower()
                host_hdr = (self.headers.get("Host") or "").strip().lower()
                if orig_netloc and host_hdr and orig_netloc == host_hdr:
                    return True
                raw_cfg = str(parent.cfg.cors_allowed_origins or "").strip()
                if raw_cfg and raw_cfg != "*":
                    allowed = {item.strip().lower() for item in raw_cfg.split(",") if item.strip()}
                    if req_origin.lower() in allowed:
                        return True
                self._send_json(403, {"ok": False, "code": "FORBIDDEN_ORIGIN", "error": "Origin reddedildi."})
                return False

            def _read_json(self) -> dict:
                ctype = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
                if ctype != "application/json":
                    raise ValueError("Content-Type application/json olmalidir.")
                length = int(self.headers.get("Content-Length", "0"))
                if length <= 0:
                    return {}
                if length > 2 * 1024 * 1024:
                    raise ValueError("Istek govdesi cok buyuk (maks 2 MB).")
                return json.loads(self.rfile.read(length).decode("utf-8"))

            def _reject_if_remote_managed(self, message: str = "Bu islem uzak sunucudan yonetilir (salt-okunur mod).") -> bool:
                if parent.cfg.remote_enabled:
                    self._send_json(403, {"ok": False, "code": "REMOTE_MANAGED", "error": message})
                    return True
                return False

            def do_GET(self):
                try:
                    self._handle_get()
                except (ValueError, KeyError, TypeError) as exc:
                    self._send_json(400, {"ok": False, "error": f"Bad request: {exc}", "code": "BAD_REQUEST"})
                except TimeoutError:
                    self._send_json(504, {"ok": False, "error": "Cihaz yanit vermedi (timeout)", "code": "TIMEOUT"})
                except (BrokenPipeError, ConnectionResetError):
                    pass
                except Exception as exc:
                    self._send_json(500, {"ok": False, "error": str(exc), "code": "INTERNAL_ERROR"})

            def _handle_get(self):
                parsed = urlparse(self.path)
                qs = parse_qs(parsed.query)

                if parsed.path.startswith("/api/") and parsed.path != "/api/health":
                    if not self._check_api_auth(qs):
                        return

                if parsed.path == "/" or parsed.path == "/index.html":
                    html = INDEX_PATH.read_bytes()
                    self._send_bytes(200, html, "text/html; charset=utf-8")

                elif parsed.path.startswith("/static/"):
                    rel = unquote(parsed.path[len("/static/"):]).lstrip("/")
                    target = (STATIC_DIR / rel).resolve()
                    try:
                        target.relative_to(STATIC_DIR.resolve())
                    except ValueError:
                        self._send_json(403, {"ok": False, "error": "Forbidden"})
                        return
                    if target.is_file():
                        ctype, _ = mimetypes.guess_type(str(target))
                        if target.suffix == ".js":
                            ctype = "application/javascript; charset=utf-8"
                        elif target.suffix == ".css":
                            ctype = "text/css; charset=utf-8"
                        elif not ctype:
                            ctype = "application/octet-stream"
                        self._send_bytes(200, target.read_bytes(), ctype)
                    else:
                        self._send_json(404, {"ok": False, "error": "Static asset not found"})

                elif parsed.path.startswith("/photos/"):
                    fname = Path(unquote(parsed.path[len("/photos/"):])).name
                    fpath = Path(parent.cfg.photos_dir) / fname
                    if fpath.is_file():
                        self._send_bytes(200, fpath.read_bytes(), "image/jpeg")
                    else:
                        self._send_json(404, {"ok": False, "error": "Photo not found"})

                elif parsed.path == "/api/qr/svg":
                    text = (qs.get("text") or [""])[0]
                    if not text:
                        self._send_json(400, {"ok": False, "error": "text gerekli"})
                        return
                    qr = segno.make(text, error="m")
                    buf = io.BytesIO()
                    qr.save(buf, kind="svg", scale=6, border=2, dark="#0f172a", light="#ffffff")
                    self._send_bytes(200, buf.getvalue(), "image/svg+xml; charset=utf-8")

                elif parsed.path == "/api/qr/png":
                    text = (qs.get("text") or [""])[0]
                    if not text:
                        self._send_json(400, {"ok": False, "error": "text gerekli"})
                        return
                    scale = max(2, min(20, int((qs.get("scale") or ["8"])[0])))
                    qr = segno.make(text, error="m")
                    buf = io.BytesIO()
                    qr.save(buf, kind="png", scale=scale, border=2, dark="#0f172a", light="#ffffff")
                    self._send_bytes(200, buf.getvalue(), "image/png")

                elif parsed.path == "/api/stream":
                    # Real-time Server-Sent Events (SSE) stream for Flutter & Web clients
                    self.send_response(200)
                    self._add_cors_headers()
                    self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                    self.send_header("Cache-Control", "no-cache")
                    self.send_header("Connection", "keep-alive")
                    self.end_headers()

                    sub_q: queue.Queue = queue.Queue(maxsize=100)
                    with parent._sse_lock:
                        parent._sse_subscribers.add(sub_q)
                    try:
                        hello = json.dumps({"online_devices": list(parent.sc500.sessions.keys())}, ensure_ascii=False)
                        self.wfile.write(f"event: connected\ndata: {hello}\n\n".encode("utf-8"))
                        self.wfile.flush()
                        while True:
                            try:
                                ev = sub_q.get(timeout=15.0)
                                data_line = json.dumps(ev, ensure_ascii=False)
                                self.wfile.write(f"event: access_event\ndata: {data_line}\n\n".encode("utf-8"))
                                self.wfile.flush()
                            except queue.Empty:
                                self.wfile.write(b": keepalive\n\n")
                                self.wfile.flush()
                    except (BrokenPipeError, ConnectionResetError, OSError):
                        pass
                    finally:
                        with parent._sse_lock:
                            parent._sse_subscribers.discard(sub_q)

                elif parsed.path == "/api/devices":
                    devs = [parent._serialize_device(d) for d in parent.storage.list_devices()]
                    self._send_json(200, {"ok": True, "devices": devs})

                elif parsed.path == "/api/users":
                    stats_map = parent.storage.get_user_access_stats()
                    users = [
                        parent._serialize_user(u, stats_map.get(int(u["enrollid"]), {}))
                        for u in parent.storage.list_users(include_deleted=False)
                    ]
                    self._send_json(200, {"ok": True, "user_version": parent.storage.get_current_user_version(), "users": users})

                elif parsed.path == "/api/qrcodes":
                    self._send_json(200, {"ok": True, "qrcodes": parent.storage.list_qrcodes()})

                elif parsed.path == "/api/events":
                    limit = max(1, min(500, int((qs.get("limit") or ["50"])[0])))
                    eid_s = (qs.get("enrollid") or [""])[0].strip()
                    kind_s = (qs.get("kind") or [""])[0].strip() or None
                    since_s = (qs.get("since_id") or [""])[0].strip()
                    events = parent.storage.recent_events(
                        limit=limit,
                        enrollid=int(eid_s) if eid_s.isdigit() else None,
                        kind=kind_s,
                        since_id=int(since_s) if since_s.isdigit() else None,
                    )
                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "unsynced_count": parent.storage.count_unsynced_events(),
                            "events": events,
                        },
                    )

                elif parsed.path == "/api/users/photo":
                    eid = int((qs.get("enrollid") or ["0"])[0])
                    b64 = parent.storage.get_user_photo(eid) if eid else ""
                    if not b64:
                        self._send_json(404, {"ok": False, "error": "Photo not found"})
                        return
                    self._send_bytes(200, base64.b64decode(b64), "image/jpeg")

                elif parsed.path == "/api/bridge/config":
                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "config": {
                                "remote_enabled": parent.cfg.remote_enabled,
                                "remote_managed": bool(parent.cfg.remote_enabled),
                                "remote_api_base": parent.cfg.remote_api_base,
                                "remote_claim_endpoint": parent.cfg.remote_claim_endpoint,
                                "remote_heartbeat_endpoint": parent.cfg.remote_heartbeat_endpoint,
                                "remote_ws_url": parent.cfg.remote_ws_url,
                                "remote_logs_endpoint": parent.cfg.remote_logs_endpoint,
                                "remote_sync_endpoint": parent.cfg.remote_sync_endpoint,
                                "remote_commands_wait_endpoint": parent.cfg.remote_commands_wait_endpoint,
                                "remote_users_endpoint": parent.cfg.remote_users_endpoint,
                                "remote_qrcodes_endpoint": parent.cfg.remote_qrcodes_endpoint,
                                "site_id": parent.cfg.site_id,
                                "site_code": str(parent.cfg.site_code or ""),
                                "bridge_id": parent.cfg.bridge_id,
                                "tls_relax_x509_strict": bool(getattr(parent.cfg, "tls_relax_x509_strict", False)),
                                "tls_ca_bundle": str(getattr(parent.cfg, "tls_ca_bundle", "") or ""),
                                "card_uid_format": parent.cfg.card_uid_format,
                                "local_ctrl_accept_v2": bool(getattr(parent.cfg, "local_ctrl_accept_v2", True)),
                                "has_api_token": bool(parent.cfg.api_token),
                                "api_token_masked": mask_secret_preview(parent.cfg.api_token),
                                "has_offline_qr_secret": bool(parent.cfg.offline_qr_secret),
                                "offline_qr_prefix": parent.cfg.offline_qr_prefix,
                                "local_api_key_configured": bool((parent.cfg.local_api_key or "").strip()),
                                "allowed_devices": list(getattr(parent.cfg, "allowed_devices", None) or []),
                                "log_sync_interval_sec": parent.cfg.log_sync_interval_sec,
                                "user_pull_interval_sec": parent.cfg.user_pull_interval_sec,
                                "heartbeat_interval_sec": parent.cfg.heartbeat_interval_sec,
                                "command_wait_timeout_sec": parent.cfg.command_wait_timeout_sec,
                                "reconcile_on_connect": parent.cfg.reconcile_on_connect,
                            },
                            "status": parent.remote.status,
                            "unsynced_count": parent.storage.count_unsynced_events(),
                        },
                    )

                elif parsed.path == "/api/health":
                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "online_devices": list(parent.sc500.sessions.keys()),
                            "unsynced_events": parent.storage.count_unsynced_events(),
                            "remote_ws_connected": parent.remote.status["ws_connected"],
                        },
                    )

                elif parsed.path == "/api/state":
                    stats_map = parent.storage.get_user_access_stats()
                    users = [
                        parent._serialize_user(u, stats_map.get(int(u["enrollid"]), {}))
                        for u in parent.storage.list_users(include_deleted=False)
                    ]
                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "remote_api_base": parent.cfg.remote_api_base,
                            "remote_managed": bool(parent.cfg.remote_enabled),
                            "remote": parent.remote.status,
                            "allow_all_qr": (False if parent.cfg.remote_enabled else parent.storage.get_setting("allow_all_qr", "0") == "1"),
                            "user_version": parent.storage.get_current_user_version(),
                            "unsynced_count": parent.storage.count_unsynced_events(),
                            "security_warnings": parent._security_warnings(),
                            "devices": [parent._serialize_device(d) for d in parent.storage.list_devices()],
                            "users": users,
                            "qrcodes": parent.storage.list_qrcodes(),
                            "events": parent.storage.recent_events(80),
                            "console": list(parent.sc500.console)[:80],
                        },
                    )

                elif parsed.path == "/api/users/detail":
                    eid = int((qs.get("enrollid") or ["0"])[0])
                    u = parent.storage.get_user_by_id(eid) if eid else None
                    if not u or u.get("deleted"):
                        self._send_json(404, {"ok": False, "error": "Kullanici bulunamadi"})
                        return
                    events = parent.storage.get_user_events(eid, limit=25)
                    stats = parent.storage.get_user_access_stats().get(eid, {"count": 0, "last_at": ""})
                    u_out = parent._serialize_user(u, stats)
                    totp = parent._generate_user_totp(eid, u)
                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "user": u_out,
                            "stats": stats,
                            "events": events,
                            "totp": totp,
                        },
                    )

                elif parsed.path == "/api/users/totp_qr":
                    eid = int((qs.get("enrollid") or ["0"])[0])
                    if not eid:
                        self._send_json(400, {"ok": False, "error": "enrollid gerekli"})
                        return
                    totp = parent._generate_user_totp(eid)
                    self._send_json(200, {"ok": True, **totp})

                elif parsed.path == "/api/events/export.csv":
                    events = parent.storage.recent_events(2000)
                    buf = io.StringIO()
                    writer = csv.writer(buf)
                    writer.writerow(["ID", "EventTime", "SN", "Kind", "EnrollID", "Mode", "InOut", "EventCode", "QR", "Access", "Source", "Synced", "Detail"])
                    for e in events:
                        writer.writerow([
                            e["id"], e["event_time"], e["sn"], e["kind"], e["enrollid"],
                            e["mode"], e["inout"], e["event_code"], "",
                            e["access"], e["source"], e["synced"], redact_text(str(e.get("detail") or "")),
                        ])
                    csv_bytes = ("\ufeff" + buf.getvalue()).encode("utf-8")
                    self._send_bytes(
                        200,
                        csv_bytes,
                        "text/csv; charset=utf-8",
                        {"Content-Disposition": 'attachment; filename="sc500_gecis_loglari.csv"'},
                    )

                elif parsed.path == "/api/device/info":
                    sn = parent._resolve_sn((qs.get("sn") or [""])[0])
                    res = parent._run_coro(parent.sc500.get_device_info(sn))
                    self._send_json(200 if res.get("ok") else 400, res)

                elif parsed.path == "/api/device/lock":
                    sn = parent._resolve_sn((qs.get("sn") or [""])[0])
                    res = parent._run_coro(parent.sc500.get_device_lock(sn))
                    self._send_json(200 if res.get("ok") else 400, res)

                elif parsed.path == "/api/device/capacity":
                    sn = parent._resolve_sn((qs.get("sn") or [""])[0])
                    res = parent._run_coro(parent.sc500.get_device_capacity(sn))
                    self._send_json(200 if res.get("ok") else 400, res)

                elif parsed.path == "/api/device/users":
                    sn = parent._resolve_sn((qs.get("sn") or [""])[0])
                    details = (qs.get("details") or ["1"])[0] in ("1", "true", "yes")
                    imp = (qs.get("import") or ["0"])[0] in ("1", "true", "yes")
                    if imp and self._reject_if_remote_managed("Cihazdan kullanici ice aktarma uzak yonetimli modda kapali."):
                        return
                    res = parent._run_coro(
                        parent.sc500.fetch_device_users(sn, with_details=details, import_to_local=imp),
                        timeout=60.0,
                    )
                    if res.get("ok") and isinstance(res.get("users"), list):
                        masked_users = []
                        for u in res["users"]:
                            u_copy = dict(u)
                            raw_pin = str(u_copy.pop("pin", "") or "").strip()
                            u_copy["has_pin"] = bool(raw_pin)
                            raw_card = str(u_copy.get("card_no") or "").strip()
                            u_copy["has_card"] = bool(raw_card)
                            u_copy["card_no"] = mask_card(raw_card) if raw_card else ""
                            masked_users.append(u_copy)
                        res = {**res, "users": masked_users}
                    self._send_json(200 if res.get("ok") else 400, res)

                else:
                    self._send_json(404, {"ok": False, "error": "Not found"})

            def do_POST(self):
                try:
                    self._handle_post()
                except (ValueError, KeyError, TypeError) as exc:
                    self._send_json(400, {"ok": False, "error": f"Bad request: {exc}", "code": "BAD_REQUEST"})
                except TimeoutError:
                    self._send_json(504, {"ok": False, "error": "Cihaz yanit vermedi (timeout)", "code": "TIMEOUT"})
                except (BrokenPipeError, ConnectionResetError):
                    pass
                except Exception as exc:
                    self._send_json(500, {"ok": False, "error": str(exc), "code": "INTERNAL_ERROR"})

            def _handle_post(self):
                parsed = urlparse(self.path)
                qs = parse_qs(parsed.query)
                if parsed.path.startswith("/api/"):
                    if not self._check_api_auth(qs):
                        return
                    if not self._check_origin():
                        return
                try:
                    body = self._read_json()
                except Exception as exc:
                    self._send_json(400, {"ok": False, "error": f"Invalid JSON: {exc}"})
                    return

                if parsed.path == "/api/opendoor":
                    sn = parent._resolve_sn(str(body.get("sn") or ""))
                    door_num = int(body.get("door_num", 1))
                    raw_source = str(body.get("source", "local_api")).strip().lower()
                    source = "local_panel" if (not raw_source or raw_source == "remote_bridge") else raw_source
                    reason = str(body.get("reason", ""))
                    res = parent._run_coro(parent.sc500.open_door(sn, door_num=door_num, source=source, reason=reason))
                    self._send_json(200 if res.get("ok") else 400, res)

                elif parsed.path == "/api/command":
                    sn = parent._resolve_sn(str(body.get("sn") or ""))
                    payload = body.get("payload") or {}
                    cmd_name = str(payload.get("cmd") or "").strip().lower()
                    blocked_remote_cmds = {
                        "cleanuser", "initsys", "cleanadmin", "cleanlog", "cleanlogphoto",
                        "setuserinfo", "deleteuser", "enableuser", "setdevinfo", "setuserlock",
                        "setdevlock", "opendoor",
                    }
                    if cmd_name in blocked_remote_cmds and self._reject_if_remote_managed(
                        f"'{cmd_name}' komutu uzak yonetimli modda engellendi."
                    ):
                        return
                    if payload.get("cloudtime") == "__NOW__":
                        payload["cloudtime"] = now_str()
                    no_wait = bool(body.get("no_wait", cmd_name == "reboot"))
                    res = parent._run_coro(parent.sc500.send_command(sn, payload, no_wait=no_wait))
                    self._send_json(200 if res.get("ok") else 400, res)

                elif parsed.path == "/api/device/info":
                    sn = parent._resolve_sn(str(body.get("sn") or ""))
                    changes = body.get("changes") or {}
                    res = parent._run_coro(parent.sc500.update_device_info(sn, changes), timeout=30.0)
                    self._send_json(200 if res.get("ok") else 400, res)

                elif parsed.path == "/api/device/lock":
                    sn = parent._resolve_sn(str(body.get("sn") or ""))
                    changes = body.get("changes") or {}
                    res = parent._run_coro(parent.sc500.update_device_lock(sn, changes), timeout=30.0)
                    self._send_json(200 if res.get("ok") else 400, res)

                elif parsed.path == "/api/device/user/enable":
                    if self._reject_if_remote_managed("Kullanicilar uzak sunucudan yonetilir (salt-okunur mod)."):
                        return
                    sn = parent._resolve_sn(str(body.get("sn") or ""))
                    eid = int(body["enrollid"])
                    enabled = bool(body.get("enabled", True))
                    res = parent._run_coro(parent.sc500.set_user_enabled(sn, eid, enabled))
                    self._send_json(200 if res.get("ok") else 400, res)

                elif parsed.path == "/api/device/maintenance":
                    sn = parent._resolve_sn(str(body.get("sn") or ""))
                    action = str(body.get("action") or "").strip().lower()
                    if action in ("cleanuser", "initsys", "cleanadmin", "cleanlog") and self._reject_if_remote_managed(
                        f"'{action}' bakim islemi uzak yonetimli modda engellendi."
                    ):
                        return
                    res = parent._run_coro(parent.sc500.maintenance_action(sn, action), timeout=30.0)
                    self._send_json(200 if res.get("ok") else 400, res)

                elif parsed.path == "/api/sync_users":
                    sn = parent._resolve_sn(str(body.get("sn") or ""))
                    force_full = bool(body.get("force_full", False))
                    res = parent._run_coro(parent.sc500.sync_device_users(sn, force_full=force_full), timeout=90.0)
                    self._send_json(200 if res.get("ok") else 400, res)

                elif parsed.path == "/api/reconcile_logs":
                    sn = parent._resolve_sn(str(body.get("sn") or ""))
                    days_back = int(body.get("days_back", 1))
                    from_date = body.get("from_date") or None
                    to_date = body.get("to_date") or None
                    res = parent._run_coro(
                        parent.sc500.reconcile_logs(sn, days_back=days_back, from_date=from_date, to_date=to_date),
                        timeout=60.0,
                    )
                    self._send_json(200 if res.get("ok") else 400, res)

                elif parsed.path == "/api/reconcile_new_logs":
                    sn = parent._resolve_sn(str(body.get("sn") or ""))
                    res = parent._run_coro(parent.sc500.fetch_new_logs(sn), timeout=60.0)
                    self._send_json(200 if res.get("ok") else 400, res)

                elif parsed.path == "/api/users/clean_inactive":
                    if self._reject_if_remote_managed("Kullanicilar uzak sunucudan yonetilir (salt-okunur mod)."):
                        return
                    inactive = parent.storage.get_inactive_or_expired_users()
                    removed_ids = []
                    for u in inactive:
                        eid = int(u["enrollid"])
                        parent.storage.mark_user_deleted(eid)
                        removed_ids.append(eid)
                    if removed_ids:
                        asyncio.run_coroutine_threadsafe(parent.sc500.sync_all_connected_devices(), parent.sc500.loop)
                    self._send_json(200, {"ok": True, "removed_count": len(removed_ids), "removed_ids": removed_ids})

                elif parsed.path == "/api/users":
                    if parent.cfg.remote_enabled:
                        self._send_json(
                            403,
                            {
                                "ok": False,
                                "code": "REMOTE_MANAGED",
                                "error": "Kullanıcılar uzak sunucudan yönetilir (salt-okunur mod).",
                            },
                        )
                        return
                    enrollid = int(body["enrollid"])
                    existing_u = parent.storage.get_user_by_id(enrollid) or {}
                    if bool(body.get("clear_card", False)):
                        card_no_val = ""
                    elif "card_no" not in body:
                        card_no_val = str(existing_u.get("card_no") or "")
                    else:
                        raw_card = str(body.get("card_no") or "").strip()
                        if raw_card.startswith("****"):
                            card_no_val = str(existing_u.get("card_no") or "")
                        else:
                            card_no_val = raw_card
                    if bool(body.get("clear_pin", False)):
                        pin_val = ""
                    elif "pin" not in body or not str(body.get("pin") or "").strip():
                        pin_val = str(existing_u.get("pin") or "")
                    else:
                        pin_val = str(body.get("pin") or "").strip()
                    u = parent.storage.upsert_user(
                        enrollid=enrollid,
                        name=str(body.get("name", "")),
                        card_no=card_no_val,
                        pin=pin_val,
                        admin=int(body.get("admin", 0)),
                        valid_from=str(body.get("valid_from", "2020-01-01 00:00:00")),
                        valid_to=str(body.get("valid_to", "2099-12-31 23:59:59")),
                        enabled=1 if body.get("enabled", True) else 0,
                        photo_b64=str(body.get("photo_b64", "")),
                        weekzone=int(body.get("weekzone", 1)),
                        apartment=str(body.get("apartment", "")),
                        phone=str(body.get("phone", "")),
                        plate_no=str(body.get("plate_no", "")),
                        role_label=str(body.get("role_label", "Sakin")),
                        notes=str(body.get("notes", "")),
                        qr_enabled=1 if body.get("qr_enabled", True) else 0,
                        clear_photo=bool(body.get("clear_photo", False)),
                    )
                    if body.get("clear_photo"):
                        for sn_key in list(parent.sc500.sessions.keys()):
                            asyncio.run_coroutine_threadsafe(
                                parent.sc500.delete_device_user(sn_key, enrollid, 50),
                                parent.sc500.loop,
                            )
                    asyncio.run_coroutine_threadsafe(parent.sc500.sync_all_connected_devices(), parent.sc500.loop)
                    u_out = parent._serialize_user(u)
                    self._send_json(200, {"ok": True, "user": u_out})

                elif parsed.path == "/api/qrcodes":
                    if self._reject_if_remote_managed("QR kodlar uzak sunucudan yonetilir (salt-okunur mod)."):
                        return
                    code = str(body.get("code", "")).strip()
                    if not code:
                        self._send_json(400, {"ok": False, "error": "code gerekli"})
                        return
                    parent.storage.upsert_qrcode(
                        code=code,
                        username=str(body.get("username", "Misafir")),
                        enrollid=int(body.get("enrollid", 1)),
                        message=str(body.get("message", "Hosgeldiniz")),
                        valid_from=str(body.get("valid_from", "2020-01-01 00:00:00")),
                        valid_to=str(body.get("valid_to", "2099-12-31 23:59:59")),
                        max_uses=int(body.get("max_uses", 0)),
                        active=1 if body.get("active", True) else 0,
                    )
                    self._send_json(200, {"ok": True})

                elif parsed.path == "/api/qr/sign":
                    if self._reject_if_remote_managed("Legacy QR imzalama uzak yonetimli modda kapali."):
                        return
                    if not bool(getattr(parent.cfg, "legacy_shared_qr_enabled", False)):
                        self._send_json(403, {"ok": False, "code": "LEGACY_QR_DISABLED", "error": "Legacy ortak QR imzalama kapali."})
                        return
                    if str(parent.cfg.offline_qr_secret or "").strip() in _PLACEHOLDER_QR_SECRETS:
                        self._send_json(400, {"ok": False, "code": "PLACEHOLDER_SECRET", "error": "Gecerli offline_qr_secret tanimli degil."})
                        return
                    qr = generate_signed_offline_qr(
                        enrollid=int(body.get("enrollid", 1)),
                        ttl_seconds=int(body.get("ttl_seconds", 300)),
                        secret=parent.cfg.offline_qr_secret,
                        prefix=parent.cfg.offline_qr_prefix,
                        one_time=bool(body.get("one_time", True)),
                    )
                    self._send_json(200, {"ok": True, "qr": qr})

                elif parsed.path == "/api/bridge/config":
                    str_fields = [
                        "remote_api_base", "remote_ws_url", "remote_logs_endpoint",
                        "remote_sync_endpoint",
                        "remote_users_endpoint", "remote_qrcodes_endpoint",
                        "site_id", "site_code", "bridge_id", "offline_qr_prefix",
                        "card_uid_format", "tls_ca_bundle",
                    ]
                    for f in str_fields:
                        if f in body:
                            setattr(parent.cfg, f, str(body[f]).strip())
                    if bool(body.get("clear_api_token", False)):
                        parent.cfg.api_token = ""
                    elif "api_token" in body and str(body["api_token"]).strip():
                        parent.cfg.api_token = str(body["api_token"]).strip()
                    if bool(body.get("clear_offline_qr_secret", False)):
                        parent.cfg.offline_qr_secret = ""
                    elif "offline_qr_secret" in body and str(body["offline_qr_secret"]).strip():
                        parent.cfg.offline_qr_secret = str(body["offline_qr_secret"]).strip()
                    if "local_ctrl_accept_v2" in body:
                        parent.cfg.local_ctrl_accept_v2 = bool(body["local_ctrl_accept_v2"])
                    if "tls_relax_x509_strict" in body:
                        parent.cfg.tls_relax_x509_strict = bool(body["tls_relax_x509_strict"])
                    if "remote_enabled" in body:
                        parent.cfg.remote_enabled = bool(body["remote_enabled"])
                    if "reconcile_on_connect" in body:
                        parent.cfg.reconcile_on_connect = bool(body["reconcile_on_connect"])
                    if "log_sync_interval_sec" in body:
                        parent.cfg.log_sync_interval_sec = max(3, int(body["log_sync_interval_sec"]))
                    if "user_pull_interval_sec" in body:
                        parent.cfg.user_pull_interval_sec = max(5, int(body["user_pull_interval_sec"]))

                    save_config(parent.cfg)
                    parent._run_coro(parent.remote.reload(), timeout=15.0)
                    self._send_json(200, {"ok": True, "status": parent.remote.status})

                elif parsed.path == "/api/bridge/test":
                    res = parent._run_coro(parent.remote.test_connection(), timeout=20.0)
                    self._send_json(200, res)

                elif parsed.path == "/api/bridge/sync_now":
                    res = parent._run_coro(parent.remote.sync_once_now(), timeout=30.0)
                    self._send_json(200 if res.get("ok") else 400, res)

                elif parsed.path == "/api/settings":
                    if "allow_all_qr" in body:
                        if body["allow_all_qr"] and self._reject_if_remote_managed(
                            "allow_all_qr uzak yonetimli modda acilamaz."
                        ):
                            return
                        parent.storage.set_setting("allow_all_qr", "1" if body["allow_all_qr"] else "0")
                    self._send_json(200, {"ok": True})

                else:
                    self._send_json(404, {"ok": False, "error": "Not found"})

            def do_DELETE(self):
                try:
                    self._handle_delete()
                except (ValueError, KeyError, TypeError) as exc:
                    self._send_json(400, {"ok": False, "error": f"Bad request: {exc}", "code": "BAD_REQUEST"})
                except TimeoutError:
                    self._send_json(504, {"ok": False, "error": "Cihaz yanit vermedi (timeout)", "code": "TIMEOUT"})
                except (BrokenPipeError, ConnectionResetError):
                    pass
                except Exception as exc:
                    self._send_json(500, {"ok": False, "error": str(exc), "code": "INTERNAL_ERROR"})

            def _handle_delete(self):
                parsed = urlparse(self.path)
                qs = parse_qs(parsed.query)
                if parsed.path.startswith("/api/"):
                    if not self._check_api_auth(qs):
                        return
                    if not self._check_origin():
                        return
                if parsed.path == "/api/qrcodes":
                    if self._reject_if_remote_managed("QR kodlar uzak sunucudan yonetilir (salt-okunur mod)."):
                        return
                    code = (qs.get("code") or [""])[0]
                    if code:
                        parent.storage.delete_qrcode(code)
                    self._send_json(200, {"ok": True})
                elif parsed.path == "/api/users":
                    if parent.cfg.remote_enabled:
                        self._send_json(
                            403,
                            {
                                "ok": False,
                                "code": "REMOTE_MANAGED",
                                "error": "Kullanıcılar uzak sunucudan yönetilir (salt-okunur mod).",
                            },
                        )
                        return
                    eid = int((qs.get("enrollid") or ["0"])[0])
                    if eid:
                        parent.storage.mark_user_deleted(eid)
                        asyncio.run_coroutine_threadsafe(parent.sc500.sync_all_connected_devices(), parent.sc500.loop)
                    self._send_json(200, {"ok": True})
                elif parsed.path == "/api/device/user":
                    if self._reject_if_remote_managed("Kullanicilar uzak sunucudan yonetilir (salt-okunur mod)."):
                        return
                    sn = parent._resolve_sn((qs.get("sn") or [""])[0])
                    eid = int((qs.get("enrollid") or ["0"])[0])
                    bnum = int((qs.get("backupnum") or ["13"])[0])
                    res = parent._run_coro(parent.sc500.delete_device_user(sn, eid, bnum))
                    self._send_json(200 if res.get("ok") else 400, res)
                else:
                    self._send_json(404, {"ok": False, "error": "Not found"})

        class ReuseThreadingHTTPServer(ThreadingHTTPServer):
            allow_reuse_address = True
            daemon_threads = True

        effective_host = self.cfg.http_host
        if not (self.cfg.local_api_key or "").strip() and effective_host not in ("127.0.0.1", "localhost", "::1"):
            effective_host = "127.0.0.1"
            self.sc500.log_console("WARN", "SEC", "local_api_key bos -> panel yalniz 127.0.0.1 uzerinde dinleniyor.")

        self._httpd = ReuseThreadingHTTPServer((effective_host, self.cfg.http_port), Handler)
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()
        self.sc500.log_console("SYS", "HTTP", f"Panel & API hazir: http://{effective_host}:{self.cfg.http_port}")

    def stop(self):
        if self._httpd:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
