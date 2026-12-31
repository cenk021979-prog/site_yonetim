import hashlib
import json
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def compute_event_uid(
    sn: str,
    enrollid: Any,
    event_time: str,
    mode: Any,
    event_code: Any,
    qr_code: str = "",
    kind: str = "",
) -> str:
    base = f"{sn}|{enrollid}|{event_time}|{mode}|{event_code}|{qr_code}"
    payload = f"{base}|{kind}" if kind else base
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class BridgeStorage:
    """Thread-safe SQLite (WAL mode) offline-first storage for SC500D Local Bridge."""

    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.lock = threading.Lock()
        self.conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.on_event: Optional[Callable[[dict], None]] = None
        self._init_schema()

    def close(self):
        with self.lock:
            self.conn.close()

    def _init_schema(self):
        with self.lock:
            cur = self.conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL;")
            cur.execute("PRAGMA synchronous=NORMAL;")
            cur.executescript(
                """
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                INSERT OR IGNORE INTO settings(key, value) VALUES ('allow_all_qr', '0');
                INSERT OR IGNORE INTO settings(key, value) VALUES ('user_version_seq', '0');
                INSERT OR IGNORE INTO settings(key, value) VALUES ('last_remote_user_cursor', '');

                CREATE TABLE IF NOT EXISTS devices (
                    sn TEXT PRIMARY KEY,
                    device_type TEXT NOT NULL DEFAULT 'sc500d',
                    model TEXT DEFAULT '',
                    firmware TEXT DEFAULT '',
                    last_ip TEXT DEFAULT '',
                    online INTEGER NOT NULL DEFAULT 0,
                    synced_version INTEGER NOT NULL DEFAULT 0,
                    last_seen TEXT NOT NULL,
                    devinfo_json TEXT DEFAULT '{}'
                );

                CREATE TABLE IF NOT EXISTS users (
                    enrollid INTEGER PRIMARY KEY,
                    name TEXT NOT NULL DEFAULT '',
                    card_no TEXT NOT NULL DEFAULT '',
                    pin TEXT NOT NULL DEFAULT '',
                    admin INTEGER NOT NULL DEFAULT 0,
                    valid_from TEXT NOT NULL DEFAULT '2020-01-01 00:00:00',
                    valid_to TEXT NOT NULL DEFAULT '2099-12-31 23:59:59',
                    enabled INTEGER NOT NULL DEFAULT 1,
                    deleted INTEGER NOT NULL DEFAULT 0,
                    version INTEGER NOT NULL DEFAULT 1,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS qrcodes (
                    code TEXT PRIMARY KEY,
                    enrollid INTEGER NOT NULL DEFAULT 1,
                    username TEXT NOT NULL DEFAULT 'Misafir',
                    message TEXT NOT NULL DEFAULT 'Hosgeldiniz',
                    valid_from TEXT NOT NULL DEFAULT '2020-01-01 00:00:00',
                    valid_to TEXT NOT NULL DEFAULT '2099-12-31 23:59:59',
                    max_uses INTEGER NOT NULL DEFAULT 0,
                    used_count INTEGER NOT NULL DEFAULT 0,
                    active INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS used_offline_qr (
                    token_hash TEXT PRIMARY KEY,
                    enrollid INTEGER,
                    used_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS used_totp_steps (
                    enrollid INTEGER NOT NULL,
                    step INTEGER NOT NULL,
                    used_at INTEGER NOT NULL,
                    PRIMARY KEY (enrollid, step)
                );

                CREATE TABLE IF NOT EXISTS access_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_uid TEXT NOT NULL UNIQUE,
                    ts TEXT NOT NULL,
                    event_time TEXT NOT NULL,
                    sn TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    enrollid INTEGER DEFAULT 0,
                    mode INTEGER DEFAULT 0,
                    inout INTEGER DEFAULT 0,
                    event_code INTEGER DEFAULT 0,
                    qr_code TEXT DEFAULT '',
                    access INTEGER,
                    source TEXT DEFAULT 'device',
                    detail TEXT NOT NULL,
                    photo_path TEXT DEFAULT '',
                    raw_json TEXT DEFAULT '',
                    synced INTEGER NOT NULL DEFAULT 0,
                    sync_attempts INTEGER NOT NULL DEFAULT 0,
                    last_sync_error TEXT DEFAULT ''
                );

                CREATE INDEX IF NOT EXISTS idx_events_synced ON access_events(synced, id);
                CREATE INDEX IF NOT EXISTS idx_users_version ON users(version);
                """
            )
            # Safe additive schema migrations for existing DBs
            user_cols = [r["name"] for r in cur.execute("PRAGMA table_info(users)").fetchall()]
            user_migrations = [
                ("photo_b64", "TEXT NOT NULL DEFAULT ''"),
                ("weekzone", "INTEGER NOT NULL DEFAULT 1"),
                ("apartment", "TEXT NOT NULL DEFAULT ''"),
                ("phone", "TEXT NOT NULL DEFAULT ''"),
                ("plate_no", "TEXT NOT NULL DEFAULT ''"),
                ("role_label", "TEXT NOT NULL DEFAULT 'Sakin'"),
                ("notes", "TEXT NOT NULL DEFAULT ''"),
                ("qr_enabled", "INTEGER NOT NULL DEFAULT 1"),
                ("totp_secret", "TEXT NOT NULL DEFAULT ''"),
                ("user_code", "INTEGER"),
                ("person_id", "INTEGER"),
                ("max_uses", "INTEGER NOT NULL DEFAULT 0"),
                ("used_count", "INTEGER NOT NULL DEFAULT 0"),
            ]
            for col_name, col_def in user_migrations:
                if col_name not in user_cols:
                    cur.execute(f"ALTER TABLE users ADD COLUMN {col_name} {col_def}")

            dev_cols = [r["name"] for r in cur.execute("PRAGMA table_info(devices)").fetchall()]
            for col_name, col_def in [
                ("local_uid", "TEXT NOT NULL DEFAULT ''"),
                ("local_control_token", "TEXT NOT NULL DEFAULT ''"),
                ("door_id", "INTEGER"),
            ]:
                if col_name not in dev_cols:
                    cur.execute(f"ALTER TABLE devices ADD COLUMN {col_name} {col_def}")

            ev_cols = [r["name"] for r in cur.execute("PRAGMA table_info(access_events)").fetchall()]
            for col_name, col_def in [
                ("pc_received_at", "TEXT NOT NULL DEFAULT ''"),
                ("user_code", "INTEGER"),
            ]:
                if col_name not in ev_cols:
                    cur.execute(f"ALTER TABLE access_events ADD COLUMN {col_name} {col_def}")
            self.conn.commit()

    # ---------- Settings ----------

    def get_setting(self, key: str, default: str = "") -> str:
        with self.lock:
            row = self.conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
            return row["value"] if row else default

    def set_setting(self, key: str, value: str):
        with self.lock:
            self.conn.execute(
                "INSERT INTO settings(key, value) VALUES(?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, str(value)),
            )
            self.conn.commit()

    def get_revoked_user_codes(self) -> set[int]:
        raw = self.get_setting("revoked_user_codes", "[]")
        try:
            data = json.loads(raw)
        except Exception:
            return set()
        if not isinstance(data, list):
            return set()
        out: set[int] = set()
        for item in data:
            try:
                val = int(item)
                if val > 0:
                    out.add(val)
            except (TypeError, ValueError):
                continue
        return out

    def set_revoked_user_codes(self, codes) -> None:
        cleaned = sorted({int(c) for c in (codes or []) if str(c).strip().isdigit() and int(c) > 0})
        self.set_setting("revoked_user_codes", json.dumps(cleaned))

    def _next_user_version_locked(self) -> int:
        row = self.conn.execute("SELECT value FROM settings WHERE key='user_version_seq'").fetchone()
        next_ver = (int(row["value"]) if row else 0) + 1
        self.conn.execute(
            "INSERT INTO settings(key, value) VALUES('user_version_seq', ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (str(next_ver),),
        )
        return next_ver

    # ---------- Devices ----------

    def upsert_device(
        self,
        sn: str,
        last_ip: str,
        online: int,
        devinfo: Optional[dict] = None,
        reset_synced_version: bool = False,
    ) -> dict:
        devinfo = devinfo or {}
        model = str(devinfo.get("modelname", ""))
        firmware = str(devinfo.get("firmware", ""))
        with self.lock:
            existing = self.conn.execute("SELECT * FROM devices WHERE sn=?", (sn,)).fetchone()
            if existing is None:
                self.conn.execute(
                    """
                    INSERT INTO devices(sn, model, firmware, last_ip, online, synced_version, last_seen, devinfo_json)
                    VALUES(?, ?, ?, ?, ?, 0, ?, ?)
                    """,
                    (sn, model, firmware, last_ip, online, now_str(), json.dumps(devinfo, ensure_ascii=False)),
                )
            else:
                new_ver = 0 if reset_synced_version else existing["synced_version"]
                self.conn.execute(
                    """
                    UPDATE devices
                    SET model=CASE WHEN ?!='' THEN ? ELSE model END,
                        firmware=CASE WHEN ?!='' THEN ? ELSE firmware END,
                        last_ip=?,
                        online=?,
                        synced_version=?,
                        last_seen=?,
                        devinfo_json=CASE WHEN ?!='{}' THEN ? ELSE devinfo_json END
                    WHERE sn=?
                    """,
                    (
                        model,
                        model,
                        firmware,
                        firmware,
                        last_ip,
                        online,
                        new_ver,
                        now_str(),
                        json.dumps(devinfo, ensure_ascii=False),
                        json.dumps(devinfo, ensure_ascii=False),
                        sn,
                    ),
                )
            self.conn.commit()
            row = self.conn.execute("SELECT * FROM devices WHERE sn=?", (sn,)).fetchone()
            return dict(row)

    def set_device_online(self, sn: str, online: int):
        with self.lock:
            self.conn.execute(
                "UPDATE devices SET online=?, last_seen=? WHERE sn=?",
                (online, now_str(), sn),
            )
            self.conn.commit()

    def mark_all_devices_offline(self) -> int:
        with self.lock:
            cur = self.conn.execute("UPDATE devices SET online=0 WHERE online!=0")
            self.conn.commit()
            return cur.rowcount or 0

    def set_device_synced_version(self, sn: str, version: int):
        with self.lock:
            self.conn.execute(
                "UPDATE devices SET synced_version=?, last_seen=? WHERE sn=?",
                (version, now_str(), sn),
            )
            self.conn.commit()

    def update_device_bridge_binding(
        self,
        sn: str,
        local_uid: str = "",
        local_control_token: str = "",
        door_id: Optional[int] = None,
    ):
        with self.lock:
            existing = self.conn.execute("SELECT sn FROM devices WHERE sn=?", (sn,)).fetchone()
            if existing is None:
                self.conn.execute(
                    """
                    INSERT INTO devices(sn, online, synced_version, last_seen, local_uid, local_control_token, door_id)
                    VALUES(?, 0, 0, ?, ?, ?, ?)
                    """,
                    (sn, now_str(), str(local_uid or ""), str(local_control_token or ""), door_id),
                )
            else:
                self.conn.execute(
                    """
                    UPDATE devices
                    SET local_uid=?,
                        local_control_token=?,
                        door_id=?
                    WHERE sn=?
                    """,
                    (str(local_uid or ""), str(local_control_token or ""), door_id, sn),
                )
            self.conn.commit()

    def get_device(self, sn: str) -> Optional[dict]:
        with self.lock:
            row = self.conn.execute("SELECT * FROM devices WHERE sn=?", (sn,)).fetchone()
            return dict(row) if row else None

    def list_devices(self) -> list[dict]:
        with self.lock:
            rows = self.conn.execute("SELECT * FROM devices ORDER BY online DESC, last_seen DESC").fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["online"] = bool(d["online"])
                try:
                    d["devinfo"] = json.loads(d.pop("devinfo_json") or "{}")
                except Exception:
                    d["devinfo"] = {}
                out.append(d)
            return out

    # ---------- Users (Single Source of Truth Mirror + Delta Versioning) ----------

    def upsert_user(
        self,
        enrollid: int,
        name: str = "",
        card_no: str = "",
        pin: str = "",
        admin: int = 0,
        valid_from: str = "2020-01-01 00:00:00",
        valid_to: str = "2099-12-31 23:59:59",
        enabled: int = 1,
        photo_b64: str = "",
        weekzone: int = 1,
        apartment: str = "",
        phone: str = "",
        plate_no: str = "",
        role_label: str = "Sakin",
        notes: str = "",
        qr_enabled: int = 1,
        clear_photo: bool = False,
        totp_secret: Optional[str] = None,
        user_code: Optional[int] = None,
        person_id: Optional[int] = None,
        max_uses: Optional[int] = None,
    ) -> dict:
        with self.lock:
            ver = self._next_user_version_locked()
            self.conn.execute(
                """
                INSERT INTO users(
                    enrollid, name, card_no, pin, admin, valid_from, valid_to, enabled, deleted,
                    version, updated_at, photo_b64, weekzone, apartment, phone, plate_no, role_label, notes, qr_enabled,
                    totp_secret, user_code, person_id, max_uses
                )
                VALUES(?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(enrollid) DO UPDATE SET
                    name=excluded.name,
                    card_no=excluded.card_no,
                    pin=excluded.pin,
                    admin=excluded.admin,
                    valid_from=excluded.valid_from,
                    valid_to=excluded.valid_to,
                    enabled=excluded.enabled,
                    deleted=0,
                    version=excluded.version,
                    updated_at=excluded.updated_at,
                    photo_b64=CASE WHEN ?=1 THEN '' WHEN excluded.photo_b64 != '' THEN excluded.photo_b64 ELSE users.photo_b64 END,
                    weekzone=excluded.weekzone,
                    apartment=excluded.apartment,
                    phone=excluded.phone,
                    plate_no=excluded.plate_no,
                    role_label=excluded.role_label,
                    notes=excluded.notes,
                    qr_enabled=excluded.qr_enabled,
                    totp_secret=CASE WHEN ?=1 THEN excluded.totp_secret ELSE users.totp_secret END,
                    user_code=CASE WHEN ?=1 THEN excluded.user_code ELSE users.user_code END,
                    person_id=CASE WHEN ?=1 THEN excluded.person_id ELSE users.person_id END,
                    max_uses=CASE WHEN ?=1 THEN excluded.max_uses ELSE users.max_uses END
                """,
                (
                    int(enrollid),
                    name,
                    str(card_no).strip(),
                    str(pin).strip(),
                    int(admin),
                    valid_from,
                    valid_to,
                    int(enabled),
                    ver,
                    now_str(),
                    photo_b64 or "",
                    int(weekzone or 1),
                    str(apartment or "").strip(),
                    str(phone or "").strip(),
                    str(plate_no or "").strip().upper(),
                    str(role_label or "Sakin").strip(),
                    str(notes or "").strip(),
                    int(qr_enabled),
                    "" if totp_secret is None else str(totp_secret),
                    user_code,
                    person_id,
                    0 if max_uses is None else int(max_uses),
                    1 if clear_photo else 0,
                    1 if totp_secret is not None else 0,
                    1 if user_code is not None else 0,
                    1 if person_id is not None else 0,
                    1 if max_uses is not None else 0,
                ),
            )
            self.conn.commit()
            row = self.conn.execute("SELECT * FROM users WHERE enrollid=?", (int(enrollid),)).fetchone()
            return dict(row)

    def mark_user_deleted(self, enrollid: int) -> int:
        with self.lock:
            ver = self._next_user_version_locked()
            self.conn.execute(
                """
                INSERT INTO users(enrollid, deleted, enabled, version, updated_at)
                VALUES(?, 1, 0, ?, ?)
                ON CONFLICT(enrollid) DO UPDATE SET
                    deleted=1,
                    enabled=0,
                    version=excluded.version,
                    updated_at=excluded.updated_at
                """,
                (int(enrollid), ver, now_str()),
            )
            self.conn.commit()
            return ver

    def list_users(self, include_deleted: bool = False) -> list[dict]:
        with self.lock:
            if include_deleted:
                rows = self.conn.execute("SELECT * FROM users ORDER BY enrollid ASC").fetchall()
            else:
                rows = self.conn.execute("SELECT * FROM users WHERE deleted=0 ORDER BY enrollid ASC").fetchall()
            return [dict(r) for r in rows]

    def get_users_since_version(self, since_version: int, full_active_only: bool = False) -> list[dict]:
        with self.lock:
            if full_active_only:
                rows = self.conn.execute(
                    "SELECT * FROM users WHERE deleted=0 AND enabled=1 ORDER BY version ASC"
                ).fetchall()
            else:
                rows = self.conn.execute(
                    "SELECT * FROM users WHERE version > ? ORDER BY version ASC",
                    (int(since_version),),
                ).fetchall()
            return [dict(r) for r in rows]

    def increment_user_use(self, enrollid: int) -> None:
        with self.lock:
            self.conn.execute(
                "UPDATE users SET used_count = used_count + 1 WHERE enrollid=?",
                (int(enrollid),),
            )
            self.conn.commit()

    def get_current_user_version(self) -> int:
        return int(self.get_setting("user_version_seq", "0"))

    def get_user_photo(self, enrollid: int) -> str:
        with self.lock:
            row = self.conn.execute("SELECT photo_b64 FROM users WHERE enrollid=?", (int(enrollid),)).fetchone()
            return row["photo_b64"] if row and row["photo_b64"] else ""

    def get_user_by_id(self, enrollid: int) -> Optional[dict]:
        with self.lock:
            row = self.conn.execute("SELECT * FROM users WHERE enrollid=?", (int(enrollid),)).fetchone()
            return dict(row) if row else None

    def get_user_by_user_code(self, user_code: int) -> Optional[dict]:
        with self.lock:
            row = self.conn.execute(
                "SELECT * FROM users WHERE user_code=? ORDER BY deleted ASC, enrollid DESC LIMIT 1",
                (int(user_code),),
            ).fetchone()
            return dict(row) if row else None

    def get_user_access_stats(self) -> dict[int, dict]:
        with self.lock:
            rows = self.conn.execute(
                """
                SELECT enrollid, COUNT(*) AS cnt, MAX(event_time) AS last_at
                FROM access_events
                WHERE enrollid > 0 AND kind IN ('punch', 'card', 'pin', 'face', 'qrcode')
                GROUP BY enrollid
                """
            ).fetchall()
            return {int(r["enrollid"]): {"count": int(r["cnt"]), "last_at": r["last_at"]} for r in rows}

    def get_inactive_or_expired_users(self) -> list[dict]:
        now_s = now_str()
        with self.lock:
            rows = self.conn.execute(
                """
                SELECT * FROM users
                WHERE deleted=0 AND (enabled=0 OR (valid_to != '' AND valid_to < ?))
                ORDER BY enrollid ASC
                """,
                (now_s,),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_user_events(self, enrollid: int, limit: int = 25) -> list[dict]:
        with self.lock:
            rows = self.conn.execute(
                """
                SELECT id, event_time, sn, kind, mode, access, source, detail, photo_path, synced
                FROM access_events
                WHERE enrollid=?
                ORDER BY event_time DESC, id DESC
                LIMIT ?
                """,
                (int(enrollid), int(limit)),
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["synced"] = int(d["synced"])
                out.append(d)
            return out

    # ---------- QR Codes ----------

    def upsert_qrcode(
        self,
        code: str,
        username: str = "Misafir",
        enrollid: int = 1,
        message: str = "Hosgeldiniz",
        valid_from: str = "2020-01-01 00:00:00",
        valid_to: str = "2099-12-31 23:59:59",
        max_uses: int = 0,
        active: int = 1,
    ):
        with self.lock:
            self.conn.execute(
                """
                INSERT INTO qrcodes(code, enrollid, username, message, valid_from, valid_to, max_uses, active, created_at)
                VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(code) DO UPDATE SET
                    enrollid=excluded.enrollid,
                    username=excluded.username,
                    message=excluded.message,
                    valid_from=excluded.valid_from,
                    valid_to=excluded.valid_to,
                    max_uses=excluded.max_uses,
                    active=excluded.active
                """,
                (code.strip(), int(enrollid), username, message, valid_from, valid_to, int(max_uses), int(active), now_str()),
            )
            self.conn.commit()

    def get_qrcode(self, code: str) -> Optional[dict]:
        with self.lock:
            row = self.conn.execute("SELECT * FROM qrcodes WHERE code=?", (code.strip(),)).fetchone()
            return dict(row) if row else None

    def increment_qrcode_use(self, code: str):
        with self.lock:
            self.conn.execute("UPDATE qrcodes SET used_count = used_count + 1 WHERE code=?", (code.strip(),))
            self.conn.commit()

    def delete_qrcode(self, code: str):
        with self.lock:
            self.conn.execute("DELETE FROM qrcodes WHERE code=?", (code.strip(),))
            self.conn.commit()

    def list_qrcodes(self) -> list[dict]:
        with self.lock:
            rows = self.conn.execute("SELECT * FROM qrcodes ORDER BY created_at DESC").fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["active"] = bool(d["active"])
                out.append(d)
            return out

    def consume_offline_qr_nonce(self, token_hash: str, enrollid: int) -> bool:
        """Returns True if first time seen (consumed), False if replay."""
        with self.lock:
            try:
                self.conn.execute(
                    "INSERT INTO used_offline_qr(token_hash, enrollid, used_at) VALUES(?, ?, ?)",
                    (token_hash, int(enrollid), now_str()),
                )
                self.conn.commit()
                return True
            except sqlite3.IntegrityError:
                return False

    def consume_totp_step(
        self,
        enrollid: int,
        step: int,
        now_ts: Optional[int] = None,
        retention_sec: int = 300,
    ) -> bool:
        """Marks (enrollid, step) as consumed for single-use GQ1 replay protection.

        Prunes entries older than retention_sec (default 5 min).
        Returns True if first use, False if already used.
        """
        ts = int(now_ts if now_ts is not None else datetime.now().timestamp())
        cutoff = ts - int(retention_sec)
        with self.lock:
            self.conn.execute("DELETE FROM used_totp_steps WHERE used_at < ?", (cutoff,))
            try:
                self.conn.execute(
                    "INSERT INTO used_totp_steps(enrollid, step, used_at) VALUES(?, ?, ?)",
                    (int(enrollid), int(step), ts),
                )
                self.conn.commit()
                return True
            except sqlite3.IntegrityError:
                self.conn.commit()
                return False

    # ---------- Access Events (Idempotent Local Queue -> Remote Sync) ----------

    def record_event(
        self,
        sn: str,
        kind: str,
        detail: str,
        event_time: Optional[str] = None,
        enrollid: int = 0,
        mode: int = 0,
        inout: int = 0,
        event_code: int = 0,
        qr_code: str = "",
        access: Optional[int] = None,
        source: str = "device",
        photo_path: str = "",
        raw_json: str = "",
        event_uid: Optional[str] = None,
        needs_remote_sync: bool = True,
        user_code: Optional[int] = None,
    ) -> tuple[bool, str]:
        """Returns (inserted_new, event_uid). Safe against duplicate delivery."""
        ev_time = event_time or now_str()
        pc_rx = now_str()
        uid = event_uid or compute_event_uid(sn, enrollid, ev_time, mode, event_code, qr_code, kind=kind)
        synced_val = 0 if needs_remote_sync else -1
        with self.lock:
            try:
                cur = self.conn.execute(
                    """
                    INSERT INTO access_events(
                        event_uid, ts, event_time, pc_received_at, sn, kind, enrollid, user_code, mode, inout,
                        event_code, qr_code, access, source, detail, photo_path, raw_json, synced
                    ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        uid,
                        pc_rx,
                        ev_time,
                        pc_rx,
                        sn,
                        kind,
                        int(enrollid or 0),
                        user_code,
                        int(mode or 0),
                        int(inout or 0),
                        int(event_code or 0),
                        qr_code or "",
                        access,
                        source,
                        detail,
                        photo_path,
                        (raw_json or "")[:4000],
                        synced_val,
                    ),
                )
                row_id = cur.lastrowid
                self.conn.commit()
            except sqlite3.IntegrityError:
                return False, uid

        if self.on_event:
            try:
                self.on_event(
                    {
                        "id": row_id,
                        "event_uid": uid,
                        "event_time": ev_time,
                        "sn": sn,
                        "kind": kind,
                        "enrollid": int(enrollid or 0),
                        "mode": int(mode or 0),
                        "inout": int(inout or 0),
                        "event_code": int(event_code or 0),
                        "qr_code": qr_code or "",
                        "access": access,
                        "source": source,
                        "detail": detail,
                        "photo_path": photo_path,
                        "synced": synced_val,
                    }
                )
            except Exception:
                pass
        return True, uid

    def get_unsynced_events(self, limit: int = 50) -> list[dict]:
        with self.lock:
            rows = self.conn.execute(
                "SELECT * FROM access_events WHERE synced=0 ORDER BY id ASC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def mark_events_synced(self, event_ids: list[int]):
        if not event_ids:
            return
        placeholders = ",".join("?" for _ in event_ids)
        with self.lock:
            self.conn.execute(
                f"UPDATE access_events SET synced=1, last_sync_error='' WHERE id IN ({placeholders})",
                event_ids,
            )
            self.conn.commit()

    def mark_events_sync_failed(self, event_ids: list[int], err: str):
        if not event_ids:
            return
        placeholders = ",".join("?" for _ in event_ids)
        with self.lock:
            self.conn.execute(
                f"UPDATE access_events SET sync_attempts = sync_attempts + 1, last_sync_error=? WHERE id IN ({placeholders})",
                [err[:300]] + event_ids,
            )
            self.conn.commit()

    def mark_events_quarantined(self, event_ids: list[int], err: str):
        if not event_ids:
            return
        placeholders = ",".join("?" for _ in event_ids)
        with self.lock:
            self.conn.execute(
                f"UPDATE access_events SET synced=-2, sync_attempts = sync_attempts + 1, last_sync_error=? WHERE id IN ({placeholders})",
                [err[:300]] + event_ids,
            )
            self.conn.commit()

    def count_quarantined_events(self) -> int:
        with self.lock:
            row = self.conn.execute("SELECT COUNT(*) AS c FROM access_events WHERE synced=-2").fetchone()
            return int(row["c"]) if row else 0

    def count_unsynced_events(self) -> int:
        with self.lock:
            row = self.conn.execute("SELECT COUNT(*) AS c FROM access_events WHERE synced=0").fetchone()
            return int(row["c"]) if row else 0

    def recent_events(
        self,
        limit: int = 50,
        enrollid: Optional[int] = None,
        kind: Optional[str] = None,
        since_id: Optional[int] = None,
    ) -> list[dict]:
        clauses = []
        params: list[Any] = []
        if enrollid is not None:
            clauses.append("enrollid = ?")
            params.append(int(enrollid))
        if kind:
            clauses.append("kind = ?")
            params.append(str(kind))
        if since_id is not None:
            clauses.append("id > ?")
            params.append(int(since_id))
        where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        params.append(int(limit))
        with self.lock:
            rows = self.conn.execute(
                f"""
                SELECT id, event_uid, ts, event_time, sn, kind, enrollid, mode, inout,
                       event_code, qr_code, access, source, detail, photo_path, synced
                FROM access_events
                {where_sql}
                ORDER BY event_time DESC, id DESC
                LIMIT ?
                """,
                params,
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["synced"] = int(d["synced"])
                out.append(d)
            return out
