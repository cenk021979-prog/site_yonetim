// SC500D Geçiş Terminali (F1) servis katmanı.
//  - Köprü kimlik doğrulama: Authorization: Bearer <id>.<48-hex> veya X-Bridge-Key (DB'de yalnız SHA-256).
//  - Fiziksel kart verisi mevcut `access_cards` tablosundan TEK KAYNAK olarak senkronize edilir.
//  - TOTP sırları ve local_control_token AES-256-GCM (SC500_SECRET_KEY || JWT_SECRET) ile şifreli saklanır.
//  - Loglara token, TOTP sırrı, imza veya tam kart UID'i ASLA yazılmaz.

import { randomBytes, randomUUID } from 'node:crypto';
import { pool } from '../db.js';
import { listAccessibleDoorsForUser, recordDoorAccessLog } from '../services/door_service.js';
import { isDoorChannelAllowed } from '../services/door_access_policy.js';
import { reconcileLocalOpenLogs } from '../services/door_log_service.js';
import { parsePositiveId } from './people_common.js';
import { PlatformError } from './errors.js';
import { isModuleEnabled } from './module_service.js';
import { isModuleActiveOnPlatform } from './platform_modules_schema.js';
import { actorFromAuthUser, recordAudit } from './audit_service.js';
import { enqueueBridgeCommand } from './sc500_access_commands.js';
import {
  DEFAULT_SYNC_LIMIT,
  MAX_SYNC_LIMIT,
  SC500_ACCESS_MODULE,
  SC500_SCHEMA_VERSION,
  bridgeKeyMatches,
  bridgeNotFound,
  conflictError,
  decryptSc500Secret,
  deriveLocalV3UserKey,
  doorNotFound,
  encryptSc500Secret,
  formatBridgeKey,
  generateBridgeKey,
  invalidBridgeKey,
  moduleDisabled,
  parseBatchEventsBody,
  parseBridgeKey,
  parseCreateBridgeBody,
  parseEnrollmentBody,
  parseHeartbeatBody,
  parseRequestId,
  parseUpsertDeviceBody,
  personNotFound,
  triggerTypeForSc500Event,
} from './sc500_access_common.js';

function isoOrNull(value) {
  if (!value) return null;
  const d = value instanceof Date ? value : new Date(value);
  return Number.isNaN(d.getTime()) ? null : d.toISOString();
}

let lastDecryptLogAt = 0;

function safeDecrypt(stored, context = 'secret') {
  if (!stored) return null;
  try {
    return decryptSc500Secret(stored);
  } catch (error) {
    const now = Date.now();
    if (now - lastDecryptLogAt > 60_000) {
      lastDecryptLogAt = now;
      console.error('[sc500] secret decrypt failed:', context, error?.code || error?.name || 'error');
    }
    return null;
  }
}

export async function enqueueSyncNowForSite(siteCode, { requestedBy = null, reason = 'sync' } = {}, db = pool) {
  const code = Number(siteCode);
  if (!Number.isSafeInteger(code) || code <= 0) return 0;
  try {
    const bRes = await db.query(
      `SELECT id FROM sc500_bridges WHERE site_code = $1 AND is_active = TRUE`,
      [code],
    );
    const bridges = bRes.rows ?? [];
    for (const b of bridges) {
      await enqueueBridgeCommand(
        {
          siteCode: code,
          bridgeId: Number(b.id),
          requestId: `sync_${reason}_${randomUUID().slice(0, 12)}`.slice(0, 64),
          action: 'sync_now',
          payload: { reason },
          ttlSec: 60,
          requestedBy,
        },
        db,
      );
    }
    return bridges.length;
  } catch (error) {
    console.error('[sc500] sync_now kuyruga alinamadi:', error?.code || error?.name || 'error');
    return 0;
  }
}

// --- Köprü Kimlik Doğrulama ---

export async function authenticateBridge(rawKey, db = pool, { allowDisabledModule = false } = {}) {
  const parsed = parseBridgeKey(rawKey);
  if (!parsed) throw invalidBridgeKey();

  const res = await db.query(
    `SELECT id, site_code, bridge_uid, name, key_hash, is_active, last_seen_at
       FROM sc500_bridges
      WHERE id = $1
      LIMIT 1`,
    [parsed.id],
  );
  const row = res.rows?.[0];
  if (!row || row.is_active !== true || !bridgeKeyMatches(parsed.secret, row.key_hash)) {
    throw invalidBridgeKey();
  }
  const siteCode = Number(row.site_code);
  const modEnabled = await isModuleEnabled(siteCode, SC500_ACCESS_MODULE);
  if (!modEnabled && !allowDisabledModule) {
    throw moduleDisabled();
  }
  return {
    id: Number(row.id),
    siteCode,
    bridgeUid: row.bridge_uid,
    name: row.name,
    ...(modEnabled ? {} : { moduleDisabled: true }),
  };
}

// --- Köprü Uçları (/bridge/v1/*) ---

export async function claimBridge(bridge, body = {}, db = pool) {
  const appVersion = typeof body.app_version === 'string' ? body.app_version.trim().slice(0, 40) : null;
  await db.query(
    `UPDATE sc500_bridges
        SET claimed_at = COALESCE(claimed_at, NOW()),
            last_seen_at = NOW(),
            app_version = COALESCE($2, app_version),
            updated_at = NOW()
      WHERE id = $1`,
    [bridge.id, appVersion],
  );
  const devicesRes = await db.query(
    `SELECT device_sn, door_id, local_uid, is_active
       FROM sc500_bridge_devices
      WHERE bridge_id = $1 AND site_code = $2
      ORDER BY id ASC`,
    [bridge.id, bridge.siteCode],
  );
  return {
    ok: true,
    schema_version: SC500_SCHEMA_VERSION,
    server_time: new Date().toISOString(),
    bridge: { id: bridge.id, bridge_uid: bridge.bridgeUid, name: bridge.name, site_code: bridge.siteCode },
    intervals: { heartbeat_seconds: 60, sync_seconds: 30, command_wait_seconds: 25 },
    devices: (devicesRes.rows ?? []).map((d) => ({
      device_sn: d.device_sn,
      door_id: d.door_id === null ? null : Number(d.door_id),
      local_uid: d.local_uid,
      is_active: d.is_active === true,
    })),
  };
}

export async function heartbeatBridge(bridge, body = {}, db = pool) {
  const { appVersion, devices, status } = parseHeartbeatBody(body);
  await db.query(
    `UPDATE sc500_bridges
        SET last_seen_at = NOW(),
            app_version = COALESCE($2, app_version),
            last_status = $3::jsonb,
            updated_at = NOW()
      WHERE id = $1`,
    [bridge.id, appVersion, JSON.stringify(status)],
  );
  for (const d of devices) {
    if (d.online) {
      await db.query(
        `UPDATE sc500_bridge_devices
            SET last_seen_at = NOW(),
                local_ip = COALESCE($3, local_ip),
                updated_at = NOW()
          WHERE bridge_id = $1 AND device_sn = $2`,
        [bridge.id, d.sn, d.local_ip],
      );
    } else {
      await db.query(
        `UPDATE sc500_bridge_devices
            SET last_seen_at = NULL,
                local_ip = COALESCE($3, local_ip),
                updated_at = NOW()
          WHERE bridge_id = $1 AND device_sn = $2`,
        [bridge.id, d.sn, d.local_ip],
      );
    }
  }
  return {
    ok: true,
    schema_version: SC500_SCHEMA_VERSION,
    server_time: new Date().toISOString(),
  };
}

export async function ingestEventsBatch(bridge, body = {}, { db = pool, logDoorAccess = recordDoorAccessLog } = {}) {
  const events = parseBatchEventsBody(body);
  if (events.length === 0) {
    return { ok: true, schema_version: SC500_SCHEMA_VERSION, accepted: 0, duplicates: 0 };
  }

  const devRes = await db.query(
    `SELECT bd.device_sn, bd.door_id, sd.door_name
       FROM sc500_bridge_devices bd
       LEFT JOIN site_doors sd ON sd.id = bd.door_id
      WHERE bd.bridge_id = $1 AND bd.site_code = $2`,
    [bridge.id, bridge.siteCode],
  );
  const doorBySn = new Map();
  for (const row of devRes.rows ?? []) {
    doorBySn.set(row.device_sn, {
      doorId: row.door_id === null ? null : Number(row.door_id),
      doorName: row.door_name || row.device_sn,
    });
  }

  let accepted = 0;
  let duplicates = 0;
  const acceptedForLog = [];

  for (const evt of events) {
    const mapped = doorBySn.get(evt.deviceSn) ?? { doorId: null, doorName: evt.deviceSn };
    const ins = await db.query(
      `INSERT INTO sc500_bridge_events (
         site_code, bridge_id, event_uid, device_sn, door_id, kind,
         event_time, pc_received_at, enrollid, user_code, access, source, detail
       )
       VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13::jsonb)
       ON CONFLICT (bridge_id, event_uid) DO NOTHING
       RETURNING id`,
      [
        bridge.siteCode,
        bridge.id,
        evt.eventUid,
        evt.deviceSn,
        mapped.doorId,
        evt.kind,
        evt.eventTime,
        evt.pcReceivedAt,
        evt.enrollid,
        evt.userCode,
        evt.access,
        evt.source,
        evt.detail === null ? null : JSON.stringify(evt.detail),
      ],
    );
    if (ins.rows?.[0]) {
      accepted += 1;
      if (evt.access === 1 && mapped.doorId !== null) {
        acceptedForLog.push({ evt, mapped });
      }
    } else {
      duplicates += 1;
    }
  }

  for (const { evt, mapped } of acceptedForLog) {
    let userName = evt.source === 'sc500_app_local' ? 'Uygulama (Yerel)' : 'SC500D Kullanıcısı';
    let userCode = evt.userCode;
    if (evt.enrollid !== null) {
      const enr = await db.query(
        `SELECT COALESCE(e.user_code, sp.user_code) AS user_code, COALESCE(NULLIF(BTRIM(u.full_name), ''), NULLIF(BTRIM(sp.full_name), ''), NULLIF(BTRIM(e.display_name), '')) AS full_name
           FROM sc500_enrollments e
           LEFT JOIN site_people sp ON sp.id = e.person_id
           LEFT JOIN users u ON u.user_code = COALESCE(e.user_code, sp.user_code)
          WHERE e.site_code = $1 AND e.enrollid = $2
          LIMIT 1`,
        [bridge.siteCode, evt.enrollid],
      );
      if (enr.rows?.[0]) {
        if (userCode === null && enr.rows[0].user_code !== null) userCode = Number(enr.rows[0].user_code);
        if (enr.rows[0].full_name) userName = enr.rows[0].full_name;
      }
    } else if (userCode !== null) {
      const usr = await db.query(`SELECT full_name FROM users WHERE user_code = $1 LIMIT 1`, [userCode]);
      if (usr.rows?.[0]?.full_name) userName = usr.rows[0].full_name;
    }

    const openedAt = evt.eventTime ? new Date(evt.eventTime) : new Date();
    const triggerType = triggerTypeForSc500Event(evt.kind, evt.source);
    try {
      await logDoorAccess({
        siteCode: bridge.siteCode,
        doorId: mapped.doorId,
        doorName: mapped.doorName,
        userCode,
        userName,
        triggerType,
        openedAt,
        deviceUid: evt.deviceSn,
      });
      if (
        db === pool
        && mapped.doorId !== null
        && (triggerType === 'sc500_app_local' || triggerType === 'sc500_nfc_tap_local')
      ) {
        await reconcileLocalOpenLogs({ siteCode: bridge.siteCode, doorId: mapped.doorId, around: openedAt }, db);
      }
    } catch (error) {
      console.error('[sc500] door_access_logs yazma hatası:', error?.code || error?.message);
    }
  }

  return {
    ok: true,
    schema_version: SC500_SCHEMA_VERSION,
    accepted,
    duplicates,
  };
}

export async function syncBridgeCredentials(bridge, query = {}, db = pool) {
  const sinceRaw = query.since !== undefined && query.since !== '' ? Number(query.since) : 0;
  const since = Number.isSafeInteger(sinceRaw) && sinceRaw >= 0 ? sinceRaw : 0;
  if (bridge?.moduleDisabled === true) {
    return {
      ok: true,
      schema_version: SC500_SCHEMA_VERSION,
      server_time: new Date().toISOString(),
      cursor: String(since),
      has_more: false,
      module_disabled: true,
      enrollments: [],
      cards: [],
      devices: [],
      revoked_users: [],
    };
  }
  const limitRaw = query.limit !== undefined ? Number(query.limit) : DEFAULT_SYNC_LIMIT;
  const limit = Number.isSafeInteger(limitRaw) && limitRaw > 0
    ? Math.min(limitRaw, MAX_SYNC_LIMIT)
    : DEFAULT_SYNC_LIMIT;

  const enrollRes = await db.query(
    `SELECT e.id, e.person_id, e.user_code, e.enrollid, e.kind, e.totp_secret_enc,
            e.valid_from, e.valid_to, e.max_uses, e.is_active, e.revoked_at, e.version,
            COALESCE(NULLIF(BTRIM(u.full_name), ''), NULLIF(BTRIM(sp.full_name), ''), NULLIF(BTRIM(e.display_name), ''), 'Uye') AS display_name
       FROM sc500_enrollments e
       LEFT JOIN site_people sp ON sp.id = e.person_id
       LEFT JOIN users u ON u.user_code = COALESCE(e.user_code, sp.user_code)
      WHERE e.site_code = $1 AND e.version > $2
      ORDER BY e.version ASC
      LIMIT $3`,
    [bridge.siteCode, since, limit + 1],
  );

  // Fiziksel kartlar mevcut access_cards tablosundan TEK KAYNAK olarak okunur.
  const cardsRes = await db.query(
    `SELECT c.id, c.person_id, c.card_uid, c.is_active, c.revoked_at, e.enrollid
       FROM access_cards c
       LEFT JOIN sc500_enrollments e ON e.site_code = c.site_code AND e.person_id = c.person_id AND e.is_active = TRUE
      WHERE c.site_code = $1
      ORDER BY c.id ASC`,
    [bridge.siteCode],
  );

  const devicesRes = await db.query(
    `SELECT device_sn, door_id, local_uid, local_control_token_enc, local_ip, is_active
       FROM sc500_bridge_devices
      WHERE bridge_id = $1 AND site_code = $2
      ORDER BY id ASC`,
    [bridge.id, bridge.siteCode],
  );

  // LOCALCTRL_V3 iptal listesi: aktif kaydı kalmayan ve en az bir pasif kaydı bulunan user_code'lar.
  // Takma ad `revoked_user_code` eski test mock'larındaki enrollment satırlarının yanlışlıkla eşleşmesini önler.
  const revokedRes = await db.query(
    `SELECT DISTINCT user_code AS revoked_user_code
       FROM sc500_enrollments
      WHERE site_code = $1
        AND user_code IS NOT NULL
        AND is_active = FALSE
        AND user_code NOT IN (
          SELECT user_code FROM sc500_enrollments
           WHERE site_code = $1 AND is_active = TRUE AND user_code IS NOT NULL
        )
      ORDER BY revoked_user_code ASC`,
    [bridge.siteCode],
  );
  const revokedUsers = [];
  for (const r of revokedRes.rows ?? []) {
    if (r.revoked_user_code === undefined || r.revoked_user_code === null) continue;
    const code = Number(r.revoked_user_code);
    if (Number.isSafeInteger(code) && code > 0) {
      revokedUsers.push(code);
    }
  }

  const rawEnrollRows = enrollRes.rows ?? [];
  const hasMore = rawEnrollRows.length > limit;
  const pageEnrollRows = hasMore ? rawEnrollRows.slice(0, limit) : rawEnrollRows;

  let nextCursor = since;
  const enrollments = pageEnrollRows.map((r) => {
    const ver = Number(r.version);
    if (ver > nextCursor) nextCursor = ver;
    return {
      enrollid: Number(r.enrollid),
      person_id: r.person_id === null ? null : Number(r.person_id),
      user_code: r.user_code === null ? null : Number(r.user_code),
      kind: r.kind,
      name: r.display_name,
      totp_secret: r.is_active === true ? safeDecrypt(r.totp_secret_enc) : null,
      valid_from: isoOrNull(r.valid_from),
      valid_to: isoOrNull(r.valid_to),
      max_uses: r.max_uses === null ? null : Number(r.max_uses),
      enabled: r.is_active === true,
      deleted: r.is_active !== true,
      version: ver,
    };
  });

  const cards = (cardsRes.rows ?? []).map((c) => ({
    card_id: Number(c.id),
    person_id: Number(c.person_id),
    enrollid: c.enrollid === null ? null : Number(c.enrollid),
    card_uid: c.card_uid,
    active: c.is_active === true,
    revoked_at: isoOrNull(c.revoked_at),
  }));

  const devices = (devicesRes.rows ?? []).map((d) => ({
    device_sn: d.device_sn,
    door_id: d.door_id === null ? null : Number(d.door_id),
    local_uid: d.local_uid,
    local_control_token: d.is_active === true ? safeDecrypt(d.local_control_token_enc) : null,
    local_ip: d.local_ip ?? null,
    is_active: d.is_active === true,
  }));

  return {
    ok: true,
    schema_version: SC500_SCHEMA_VERSION,
    server_time: new Date().toISOString(),
    cursor: String(nextCursor),
    has_more: hasMore,
    enrollments,
    cards,
    devices,
    revoked_users: revokedUsers,
  };
}

// --- Yönetici Uçları (/manager/sites/:siteCode/sc500/*) ---

export async function listBridges(siteCode, db = pool) {
  const bridgesRes = await db.query(
    `SELECT id, bridge_uid, name, key_last4, is_active, revoked_at, claimed_at, last_seen_at, app_version, last_status, created_at
       FROM sc500_bridges
      WHERE site_code = $1
      ORDER BY is_active DESC, id DESC`,
    [siteCode],
  );
  const devicesRes = await db.query(
    `SELECT bd.id, bd.bridge_id, bd.device_sn, bd.door_id, sd.door_name, bd.local_uid, bd.local_ip,
            bd.is_active, bd.last_seen_at, (bd.local_control_token_enc IS NOT NULL) AS has_local_token
       FROM sc500_bridge_devices bd
       LEFT JOIN site_doors sd ON sd.id = bd.door_id
      WHERE bd.site_code = $1
      ORDER BY bd.id ASC`,
    [siteCode],
  );
  const byBridge = new Map();
  for (const d of devicesRes.rows ?? []) {
    const bid = Number(d.bridge_id);
    if (!byBridge.has(bid)) byBridge.set(bid, []);
    byBridge.get(bid).push({
      id: Number(d.id),
      device_sn: d.device_sn,
      door_id: d.door_id === null ? null : Number(d.door_id),
      door_name: d.door_name ?? null,
      local_uid: d.local_uid,
      local_ip: d.local_ip ?? null,
      is_active: d.is_active === true,
      has_local_token: d.has_local_token === true,
      last_seen_at: isoOrNull(d.last_seen_at),
    });
  }
  return {
    items: (bridgesRes.rows ?? []).map((b) => ({
      id: Number(b.id),
      bridge_uid: b.bridge_uid,
      name: b.name,
      key_last4: b.key_last4,
      is_active: b.is_active === true,
      revoked_at: isoOrNull(b.revoked_at),
      claimed_at: isoOrNull(b.claimed_at),
      last_seen_at: isoOrNull(b.last_seen_at),
      app_version: b.app_version ?? null,
      last_status: b.last_status ?? null,
      created_at: isoOrNull(b.created_at),
      devices: byBridge.get(Number(b.id)) ?? [],
    })),
  };
}

export async function createBridge({ siteCode, actor, body }, db = pool) {
  const { bridgeUid, name } = parseCreateBridgeBody(body);
  const generated = generateBridgeKey();
  const userCode = actorFromAuthUser(actor).userCode;
  let row;
  try {
    const res = await db.query(
      `INSERT INTO sc500_bridges (site_code, bridge_uid, name, key_hash, key_last4, created_by)
       VALUES ($1, $2, $3, $4, $5, $6)
       RETURNING id, bridge_uid, name, key_last4, is_active, created_at`,
      [siteCode, bridgeUid, name, generated.hash, generated.last4, userCode],
    );
    row = res.rows[0];
  } catch (error) {
    if (error?.code === '23505') {
      throw conflictError('BRIDGE_EXISTS', 'Bu sitede aynı bridge_uid zaten aktif.');
    }
    throw error;
  }
  const bridgeId = Number(row.id);
  await recordAudit(db, {
    actor,
    action: 'sc500_bridge.created',
    siteCode,
    targetType: 'sc500_bridge',
    targetId: String(bridgeId),
    details: { bridge_uid: bridgeUid, key_last4: generated.last4 },
  });
  return {
    item: {
      id: bridgeId,
      bridge_uid: row.bridge_uid,
      name: row.name,
      key_last4: row.key_last4,
      is_active: row.is_active === true,
      created_at: isoOrNull(row.created_at),
      devices: [],
    },
    bridge_key: formatBridgeKey(bridgeId, generated.secret),
  };
}

export async function revokeBridge({ siteCode, actor, rawId }, db = pool) {
  const bridgeId = parsePositiveId(rawId);
  if (bridgeId === null) throw bridgeNotFound();
  const isCustomDb = db !== pool;
  const client = isCustomDb ? db : await pool.connect();
  try {
    if (!isCustomDb) await client.query('BEGIN');
    const res = await client.query(
      `UPDATE sc500_bridges
          SET is_active = FALSE, revoked_at = NOW(), updated_at = NOW()
        WHERE id = $1 AND site_code = $2 AND is_active = TRUE
        RETURNING id, bridge_uid`,
      [bridgeId, siteCode],
    );
    if (!res.rows?.[0]) throw bridgeNotFound();
    await client.query(
      `UPDATE sc500_bridge_devices
          SET is_active = FALSE, updated_at = NOW()
        WHERE bridge_id = $1 AND site_code = $2 AND is_active = TRUE`,
      [bridgeId, siteCode],
    );
    await recordAudit(client, {
      actor,
      action: 'sc500_bridge.revoked',
      siteCode,
      targetType: 'sc500_bridge',
      targetId: String(bridgeId),
      details: { bridge_uid: res.rows[0].bridge_uid },
    }, { inTransaction: !isCustomDb });
    if (!isCustomDb) await client.query('COMMIT');
    return { ok: true, id: bridgeId };
  } catch (error) {
    if (!isCustomDb) await client.query('ROLLBACK').catch(() => {});
    throw error;
  } finally {
    if (!isCustomDb) client.release();
  }
}

export async function upsertBridgeDevice({ siteCode, actor, rawBridgeId, body }, db = pool) {
  const bridgeId = parsePositiveId(rawBridgeId);
  if (bridgeId === null) throw bridgeNotFound();
  const input = parseUpsertDeviceBody(body);

  const bRes = await db.query(
    `SELECT id FROM sc500_bridges WHERE id = $1 AND site_code = $2 AND is_active = TRUE LIMIT 1`,
    [bridgeId, siteCode],
  );
  if (!bRes.rows?.[0]) throw bridgeNotFound();

  if (input.doorId !== null) {
    const dRes = await db.query(
      `SELECT id FROM site_doors WHERE id = $1 AND site_code = $2 LIMIT 1`,
      [input.doorId, siteCode],
    );
    if (!dRes.rows?.[0]) throw doorNotFound();
  }

  const existing = await db.query(
    `SELECT id, local_control_token_enc FROM sc500_bridge_devices WHERE bridge_id = $1 AND device_sn = $2 LIMIT 1`,
    [bridgeId, input.deviceSn],
  );
  const existingTokenEnc = existing.rows?.[0]?.local_control_token_enc ?? null;
  const tokenEnc = (!existingTokenEnc || input.rotateLocalToken)
    ? encryptSc500Secret(randomBytes(24).toString('hex'))
    : existingTokenEnc;

  let row;
  try {
    const up = await db.query(
      `INSERT INTO sc500_bridge_devices (site_code, bridge_id, device_sn, door_id, local_uid, local_control_token_enc, local_ip, is_active)
       VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
       ON CONFLICT (bridge_id, device_sn) DO UPDATE
          SET door_id = EXCLUDED.door_id,
              local_uid = EXCLUDED.local_uid,
              local_control_token_enc = EXCLUDED.local_control_token_enc,
              local_ip = COALESCE(EXCLUDED.local_ip, sc500_bridge_devices.local_ip),
              is_active = EXCLUDED.is_active,
              updated_at = NOW()
       RETURNING id, bridge_id, device_sn, door_id, local_uid, local_ip, is_active, (local_control_token_enc IS NOT NULL) AS has_local_token`,
      [siteCode, bridgeId, input.deviceSn, input.doorId, input.localUid, tokenEnc, input.localIp, input.isActive],
    );
    row = up.rows[0];
  } catch (error) {
    if (error?.code === '23505') {
      throw conflictError('LOCAL_UID_EXISTS', 'Bu sanal UID bu sitede başka bir cihaza atanmış.');
    }
    throw error;
  }
  if (input.doorId !== null && input.isActive !== false) {
    if (await isModuleActiveOnPlatform('door_control', db)) {
      const actorUserCode = actorFromAuthUser(actor).userCode;
      await db.query(
        `INSERT INTO site_modules (site_code, module_code, enabled, updated_by, updated_at)
         VALUES ($1, 'door_control', TRUE, $2, NOW())
         ON CONFLICT (site_code, module_code) DO NOTHING`,
        [siteCode, actorUserCode],
      );
    }
  }
  const tokenRotated = !existingTokenEnc || input.rotateLocalToken;
  await recordAudit(db, {
    actor,
    action: 'sc500_device.upserted',
    siteCode,
    targetType: 'sc500_bridge_device',
    targetId: String(row.id),
    details: { bridge_id: bridgeId, local_uid: row.local_uid, door_id: input.doorId, token_rotated: tokenRotated },
  });
  if (tokenRotated || input.isActive === false) {
    await enqueueSyncNowForSite(siteCode, { requestedBy: actorFromAuthUser(actor).userCode, reason: 'device_upserted' }, db);
  }
  return {
    item: {
      id: Number(row.id),
      bridge_id: Number(row.bridge_id),
      device_sn: row.device_sn,
      door_id: row.door_id === null ? null : Number(row.door_id),
      local_uid: row.local_uid,
      local_ip: row.local_ip ?? null,
      is_active: row.is_active === true,
      has_local_token: row.has_local_token === true,
    },
  };
}

export async function createOrEnsureEnrollment({ siteCode, actor, body }) {
  const input = parseEnrollmentBody(body);
  const client = await pool.connect();
  try {
    await client.query('BEGIN');
    // Deadlock prevention: lock site_people FOR KEY SHARE BEFORE advisory lock (matches card/people flows).
    let lockedPerson = null;
    if (input.personId !== null) {
      const pRes = await client.query(
        `SELECT id, user_code FROM site_people WHERE id = $1 AND site_code = $2 AND is_active = TRUE LIMIT 1 FOR KEY SHARE`,
        [input.personId, siteCode],
      );
      if (!pRes.rows?.[0]) throw personNotFound();
      lockedPerson = pRes.rows[0];
    }
    await client.query(`SELECT pg_advisory_xact_lock(hashtext($1))`, [`sc500_enroll:${siteCode}`]);

    let userCode = null;
    if (lockedPerson !== null) {
      userCode = lockedPerson.user_code === null ? null : Number(lockedPerson.user_code);

      const existing = await client.query(
        `SELECT id, enrollid, kind, totp_secret_enc, valid_from, valid_to, max_uses, is_active, version
           FROM sc500_enrollments
          WHERE site_code = $1 AND person_id = $2 AND is_active = TRUE
          LIMIT 1`,
        [siteCode, input.personId],
      );
      if (existing.rows?.[0]) {
        const cur = existing.rows[0];
        let nextEnc = cur.totp_secret_enc;
        let bumped = false;
        if (!nextEnc || input.rotateTotpSecret) {
          nextEnc = encryptSc500Secret(randomBytes(20).toString('hex'));
          const upd = await client.query(
            `UPDATE sc500_enrollments
                SET totp_secret_enc = $2,
                    user_code = COALESCE($3, user_code),
                    version = nextval(pg_get_serial_sequence('sc500_enrollments', 'version')),
                    updated_at = NOW()
              WHERE id = $1
              RETURNING version`,
            [cur.id, nextEnc, userCode],
          );
          cur.version = upd.rows[0].version;
          bumped = true;
          await recordAudit(client, {
            actor,
            action: 'sc500_enrollment.totp_rotated',
            siteCode,
            targetType: 'sc500_enrollment',
            targetId: String(cur.id),
            details: { enrollid: Number(cur.enrollid), person_id: input.personId },
          }, { inTransaction: true });
        }
        await client.query('COMMIT');
        if (bumped) {
          await enqueueSyncNowForSite(siteCode, { requestedBy: actorFromAuthUser(actor).userCode, reason: 'totp_rotated' });
        }
        return {
          created: false,
          rotated: bumped,
          item: {
            id: Number(cur.id),
            enrollid: Number(cur.enrollid),
            person_id: input.personId,
            user_code: userCode,
            kind: cur.kind,
            valid_from: isoOrNull(cur.valid_from),
            valid_to: isoOrNull(cur.valid_to),
            max_uses: cur.max_uses === null ? null : Number(cur.max_uses),
            is_active: true,
            version: Number(cur.version),
          },
        };
      }
    }

    const nextIdRes = await client.query(
      `SELECT COALESCE(MAX(enrollid), 0) + 1 AS next_id FROM sc500_enrollments WHERE site_code = $1`,
      [siteCode],
    );
    const enrollid = Number(nextIdRes.rows[0].next_id);
    const secretEnc = encryptSc500Secret(randomBytes(20).toString('hex'));

    const ins = await client.query(
      `INSERT INTO sc500_enrollments (
         site_code, person_id, user_code, enrollid, kind, display_name,
         totp_secret_enc, valid_from, valid_to, max_uses
       )
       VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)
       RETURNING id, enrollid, kind, valid_from, valid_to, max_uses, is_active, version`,
      [
        siteCode,
        input.personId,
        userCode,
        enrollid,
        input.kind,
        input.displayName,
        secretEnc,
        input.validFrom,
        input.validTo,
        input.maxUses,
      ],
    );
    const row = ins.rows[0];
    await recordAudit(client, {
      actor,
      action: 'sc500_enrollment.created',
      siteCode,
      targetType: 'sc500_enrollment',
      targetId: String(row.id),
      details: { enrollid, kind: row.kind, person_id: input.personId },
    }, { inTransaction: true });
    await client.query('COMMIT');
    await enqueueSyncNowForSite(siteCode, { requestedBy: actorFromAuthUser(actor).userCode, reason: 'enroll_created' });
  return {
    created: true,
    rotated: false,
    item: {
      id: Number(row.id),
      enrollid: Number(row.enrollid),
      person_id: input.personId,
      user_code: userCode,
      kind: row.kind,
      valid_from: isoOrNull(row.valid_from),
      valid_to: isoOrNull(row.valid_to),
      max_uses: row.max_uses === null ? null : Number(row.max_uses),
      is_active: true,
      version: Number(row.version),
    },
  };
  } catch (error) {
    await client.query('ROLLBACK').catch(() => {});
    throw error;
  } finally {
    client.release();
  }
}

// --- Sakin: Kişiye Özel SC500D TOTP QR Kimlikleri (F3) ---

export async function getMySc500Credentials(
  authUser,
  query = {},
  {
    db = pool,
    listDoors = listAccessibleDoorsForUser,
    isPlatformActive = isModuleActiveOnPlatform,
  } = {},
) {
  const userCode = actorFromAuthUser(authUser).userCode;
  if (userCode === null) return { items: [] };
  if (!(await isPlatformActive(SC500_ACCESS_MODULE))) {
    return { items: [] };
  }

  let siteFilter = null;
  if (query.site_code !== undefined && query.site_code !== null && query.site_code !== '') {
    siteFilter = parsePositiveId(query.site_code);
    if (siteFilter === null) return { items: [] };
  }

  const accessibleDoors = await listDoors(authUser);
  const doorsBySite = new Map();
  for (const d of accessibleDoors ?? []) {
    const sc = Number(d.site_code);
    const did = Number(d.id ?? d.door_id);
    if (!Number.isSafeInteger(sc) || !Number.isSafeInteger(did)) continue;
    if (siteFilter !== null && sc !== siteFilter) continue;
    if (d.feature_qr_enabled !== undefined || d.qr_entry_active !== undefined) {
      if (!isDoorChannelAllowed({ door: d, channel: 'qr', authUser })) continue;
    }
    if (!doorsBySite.has(sc)) doorsBySite.set(sc, new Map());
    doorsBySite.get(sc).set(did, {
      door_id: did,
      door_name: d.door_name || `Kapı #${did}`,
    });
  }
  if (doorsBySite.size === 0) {
    return { items: [] };
  }

  const siteCodes = [...doorsBySite.keys()];
  const enrollRes = await db.query(
    `SELECT e.site_code, s.name AS site_name, e.enrollid, e.kind, e.totp_secret_enc, e.valid_from, e.valid_to
       FROM sc500_enrollments e
       INNER JOIN sites s ON s.site_code = e.site_code
       INNER JOIN site_modules sm ON sm.site_code = e.site_code AND sm.module_code = $2 AND sm.enabled = TRUE
       LEFT JOIN site_people sp ON sp.id = e.person_id
      WHERE e.is_active = TRUE
        AND e.totp_secret_enc IS NOT NULL
        AND e.site_code = ANY($1::BIGINT[])
        AND (e.user_code = $3 OR sp.user_code = $3)
        AND (e.valid_to IS NULL OR e.valid_to > NOW())
      ORDER BY e.site_code ASC, e.id DESC`,
    [siteCodes, SC500_ACCESS_MODULE, userCode],
  );
  if (!enrollRes.rows?.length) {
    return { items: [] };
  }

  const devRes = await db.query(
    `SELECT bd.site_code, bd.door_id, bd.local_uid
       FROM sc500_bridge_devices bd
       INNER JOIN sc500_bridges b ON b.id = bd.bridge_id AND b.is_active = TRUE
      WHERE bd.is_active = TRUE
        AND bd.door_id IS NOT NULL
        AND bd.site_code = ANY($1::BIGINT[])
      ORDER BY bd.id ASC`,
    [siteCodes],
  );
  const sc500DoorsBySite = new Map();
  for (const row of devRes.rows ?? []) {
    const sc = Number(row.site_code);
    const did = Number(row.door_id);
    const allowedMap = doorsBySite.get(sc);
    if (!allowedMap || !allowedMap.has(did)) continue;
    if (!sc500DoorsBySite.has(sc)) sc500DoorsBySite.set(sc, []);
    const existing = sc500DoorsBySite.get(sc);
    if (!existing.some((x) => x.door_id === did)) {
      existing.push({
        door_id: did,
        door_name: allowedMap.get(did).door_name,
        local_uid: row.local_uid,
      });
    }
  }

  const items = [];
  const seenSites = new Set();
  for (const row of enrollRes.rows) {
    const sc = Number(row.site_code);
    if (seenSites.has(sc)) continue;
    const doors = sc500DoorsBySite.get(sc) ?? [];
    if (doors.length === 0) continue;
    const secret = safeDecrypt(row.totp_secret_enc);
    if (!secret) continue;
    seenSites.add(sc);
    items.push({
      site_code: sc,
      site_name: row.site_name || `Site ${sc}`,
      enrollid: Number(row.enrollid),
      kind: row.kind,
      secret,
      step: 30,
      format: 'GQ1',
      valid_from: isoOrNull(row.valid_from),
      valid_to: isoOrNull(row.valid_to),
      doors,
    });
  }
  return { items };
}

// --- F4: Kapı Durumu Yerel Kontrol Yedeği & Token Döndürme Kancası ---

const SC500_ONLINE_WINDOW_MS = 180 * 1000;

function isFreshTimestamp(value, nowMs = Date.now(), windowMs = SC500_ONLINE_WINDOW_MS) {
  if (!value) return false;
  const d = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(d.getTime())) return false;
  return (nowMs - d.getTime()) <= windowMs;
}

export async function getSc500LocalControlForDoor(
  { siteCode, doorId, allowLocal = true, userCode = null },
  db = pool,
  { isPlatformActive = isModuleActiveOnPlatform, nowMs = Date.now() } = {},
) {
  const sc = Number(siteCode);
  const did = Number(doorId);
  if (!Number.isSafeInteger(sc) || sc <= 0 || !Number.isSafeInteger(did) || did <= 0) {
    return null;
  }
  if (!(await isPlatformActive(SC500_ACCESS_MODULE))) {
    return null;
  }

  const res = await db.query(
    `SELECT bd.device_sn, bd.local_uid, bd.local_ip, bd.local_control_token_enc, bd.last_seen_at,
            b.last_seen_at AS bridge_last_seen_at
       FROM sc500_bridge_devices bd
       INNER JOIN sc500_bridges b ON b.id = bd.bridge_id
       INNER JOIN site_modules sm ON sm.site_code = bd.site_code AND sm.module_code = $3 AND sm.enabled = TRUE
      WHERE bd.site_code = $1
        AND bd.door_id = $2
        AND bd.is_active = TRUE
        AND b.is_active = TRUE
      ORDER BY b.last_seen_at DESC NULLS LAST, bd.last_seen_at DESC NULLS LAST, bd.id ASC
      LIMIT 1`,
    [sc, did, SC500_ACCESS_MODULE],
  );
  const row = res.rows?.[0];
  if (!row) {
    return null;
  }

  const token = allowLocal === true ? safeDecrypt(row.local_control_token_enc) : null;
  const online = isFreshTimestamp(row.bridge_last_seen_at, nowMs)
    && isFreshTimestamp(row.last_seen_at, nowMs);
  const localIp = row.local_ip ?? null;
  const localControl = {
    token,
    ip: localIp,
    port: 8765,
    available: allowLocal === true && Boolean(token),
  };

  const parsedUserCode = Number(userCode);
  if (allowLocal === true && token && Number.isSafeInteger(parsedUserCode) && parsedUserCode > 0) {
    localControl.proto = 3;
    localControl.user_code = parsedUserCode;
    localControl.user_key = deriveLocalV3UserKey(token, parsedUserCode);
  }

  return {
    device_uid: row.local_uid,
    device_sn: row.device_sn,
    hw: 'sc500d',
    online,
    local_ip: localIp,
    last_seen_at: isoOrNull(row.last_seen_at),
    local_control: localControl,
  };
}

export async function rotateSc500TokensForSite(
  { siteCode, reason, force = false },
  db = pool,
  { isPlatformActive = isModuleActiveOnPlatform } = {},
) {
  const code = Number(siteCode);
  if (!Number.isSafeInteger(code) || code <= 0) {
    return 0;
  }
  if (!force && !(await isPlatformActive(SC500_ACCESS_MODULE))) {
    return 0;
  }
  const devRes = await db.query(
    `SELECT id
       FROM sc500_bridge_devices
      WHERE site_code = $1
        AND is_active = TRUE`,
    [code],
  );
  const rows = devRes.rows ?? [];
  if (rows.length === 0) {
    return 0;
  }
  for (const row of rows) {
    const tokenEnc = encryptSc500Secret(randomBytes(24).toString('hex'));
    await db.query(
      `UPDATE sc500_bridge_devices
          SET local_control_token_enc = $2,
              updated_at = NOW()
        WHERE id = $1`,
      [Number(row.id), tokenEnc],
    );
  }
  console.info('[sc500] Site local_control_token döndürüldü:', { siteCode: code, count: rows.length, reason });
  await enqueueSyncNowForSite(code, { reason: 'token_rot' }, db);
  return rows.length;
}

export async function rotateSc500TokensForDoor(
  { siteCode, doorId, reason },
  db = pool,
  { isPlatformActive = isModuleActiveOnPlatform } = {},
) {
  const sc = Number(siteCode);
  const did = Number(doorId);
  if (!Number.isSafeInteger(sc) || sc <= 0 || !Number.isSafeInteger(did) || did <= 0) {
    return 0;
  }
  if (!(await isPlatformActive(SC500_ACCESS_MODULE))) {
    return 0;
  }
  const devRes = await db.query(
    `SELECT id
       FROM sc500_bridge_devices
      WHERE site_code = $1
        AND door_id = $2
        AND is_active = TRUE`,
    [sc, did],
  );
  const rows = devRes.rows ?? [];
  if (rows.length === 0) {
    return 0;
  }
  for (const row of rows) {
    const tokenEnc = encryptSc500Secret(randomBytes(24).toString('hex'));
    await db.query(
      `UPDATE sc500_bridge_devices
          SET local_control_token_enc = $2,
              updated_at = NOW()
        WHERE id = $1`,
      [Number(row.id), tokenEnc],
    );
  }
  console.info('[sc500] Kapı local_control_token döndürüldü:', { siteCode: sc, doorId: did, count: rows.length, reason });
  await enqueueSyncNowForSite(sc, { reason: 'door_token_rot' }, db);
  return rows.length;
}

export async function listEnrollments(siteCode, query = {}, db = pool) {
  const code = Number(siteCode);
  const activeOnly = query.status !== 'all' && query.status !== 'revoked';
  const revokedOnly = query.status === 'revoked';
  const params = [code];
  const where = ['e.site_code = $1'];
  if (activeOnly) where.push('e.is_active = TRUE');
  if (revokedOnly) where.push('e.is_active = FALSE');
  const res = await db.query(
    `SELECT e.id, e.enrollid, e.person_id, e.user_code, e.kind, e.display_name,
            e.valid_from, e.valid_to, e.max_uses, e.is_active, e.revoked_at, e.version, e.created_at,
            (e.totp_secret_enc IS NOT NULL) AS has_totp_secret
       FROM sc500_enrollments e
      WHERE ${where.join(' AND ')}
      ORDER BY e.id DESC
      LIMIT 500`,
    params,
  );
  return {
    items: (res.rows ?? []).map((r) => ({
      id: Number(r.id),
      enrollid: Number(r.enrollid),
      person_id: r.person_id === null ? null : Number(r.person_id),
      user_code: r.user_code === null ? null : Number(r.user_code),
      kind: r.kind,
      display_name: r.display_name ?? null,
      valid_from: isoOrNull(r.valid_from),
      valid_to: isoOrNull(r.valid_to),
      max_uses: r.max_uses === null ? null : Number(r.max_uses),
      is_active: r.is_active === true,
      revoked_at: isoOrNull(r.revoked_at),
      version: Number(r.version),
      has_totp_secret: r.has_totp_secret === true,
      created_at: isoOrNull(r.created_at),
    })),
  };
}

export async function revokeEnrollment({ siteCode, actor, rawId }, db = pool) {
  const id = parsePositiveId(rawId);
  if (id === null) {
    throw new PlatformError(404, 'ENROLLMENT_NOT_FOUND', 'Kayıt bulunamadı.');
  }
  const isCustomDb = db !== pool;
  const client = isCustomDb ? db : await pool.connect();
  try {
    if (!isCustomDb) await client.query('BEGIN');
    await client.query(`SELECT pg_advisory_xact_lock(hashtext($1))`, [`sc500_enroll:${siteCode}`]);
    const upd = await client.query(
      `UPDATE sc500_enrollments
          SET is_active = FALSE,
              revoked_at = NOW(),
              version = nextval(pg_get_serial_sequence('sc500_enrollments', 'version')),
              updated_at = NOW()
        WHERE id = $1 AND site_code = $2 AND is_active = TRUE
        RETURNING id, enrollid, person_id, user_code, version`,
      [id, siteCode],
    );
    const row = upd.rows?.[0];
    if (!row) {
      throw new PlatformError(404, 'ENROLLMENT_NOT_FOUND', 'Aktif kayıt bulunamadı.');
    }
    await recordAudit(client, {
      actor,
      action: 'sc500_enrollment.revoked',
      siteCode,
      targetType: 'sc500_enrollment',
      targetId: String(row.id),
      details: { enrollid: Number(row.enrollid), person_id: row.person_id === null ? null : Number(row.person_id) },
    }, { inTransaction: !isCustomDb });
    if (!isCustomDb) await client.query('COMMIT');
    await enqueueSyncNowForSite(siteCode, { requestedBy: actorFromAuthUser(actor).userCode, reason: 'enroll_revoked' }, db);
    return {
      ok: true,
      item: {
        id: Number(row.id),
        enrollid: Number(row.enrollid),
        is_active: false,
        version: Number(row.version),
      },
    };
  } catch (error) {
    if (!isCustomDb) await client.query('ROLLBACK').catch(() => {});
    throw error;
  } finally {
    if (!isCustomDb) client.release();
  }
}

export async function revokeSc500AccessForPerson(client, { siteCode, personId, userCode = null, anonymize = false }) {
  const sc = Number(siteCode);
  const pid = Number(personId);
  if (!Number.isSafeInteger(sc) || sc <= 0 || !Number.isSafeInteger(pid) || pid <= 0) return 0;
  await client.query(`SELECT pg_advisory_xact_lock(hashtext($1))`, [`sc500_enroll:${sc}`]);
  const parsedUserCode = userCode === null || userCode === undefined ? null : Number(userCode);
  const setCols = anonymize
    ? `is_active = FALSE, revoked_at = NOW(), display_name = NULL, user_code = NULL, totp_secret_enc = NULL, version = nextval(pg_get_serial_sequence('sc500_enrollments', 'version')), updated_at = NOW()`
    : `is_active = FALSE, revoked_at = NOW(), version = nextval(pg_get_serial_sequence('sc500_enrollments', 'version')), updated_at = NOW()`;
  const upd = await client.query(
    `UPDATE sc500_enrollments
        SET ${setCols}
      WHERE site_code = $1
        AND is_active = TRUE
        AND (person_id = $2 OR ($3::INTEGER IS NOT NULL AND user_code = $3::INTEGER))`,
    [sc, pid, Number.isSafeInteger(parsedUserCode) && parsedUserCode > 0 ? parsedUserCode : null],
  );
  await client.query(
    `UPDATE access_cards
        SET is_active = FALSE, revoked_at = NOW(), updated_at = NOW()
      WHERE site_code = $1 AND person_id = $2 AND is_active = TRUE`,
    [sc, pid],
  );
  return Number(upd?.rowCount ?? 0);
}

export async function deactivateSc500DevicesForDoor(siteCode, doorId, { reason = 'door_removed', db = pool } = {}) {
  const sc = Number(siteCode);
  const did = Number(doorId);
  if (!Number.isSafeInteger(sc) || sc <= 0 || !Number.isSafeInteger(did) || did <= 0) return 0;
  try {
    const upd = await db.query(
      `UPDATE sc500_bridge_devices
          SET is_active = FALSE,
              door_id = NULL,
              updated_at = NOW()
        WHERE site_code = $1 AND door_id = $2`,
      [sc, did],
    );
    const count = Number(upd?.rowCount ?? 0);
    if (count > 0) {
      console.info('[sc500] Kapı cihaz eşlemesi pasifleştirildi:', { siteCode: sc, doorId: did, count, reason });
    }
    return count;
  } catch (error) {
    console.error('[sc500] deactivateSc500DevicesForDoor basarisiz:', error?.code || error?.name || 'error');
    return 0;
  }
}

export async function revokeSc500AccessForUser(client, { userCode, anonymize = false }) {
  const uc = Number(userCode);
  if (!Number.isSafeInteger(uc) || uc <= 0) return { sites: [], revokedEnrollments: 0 };
  const sitesRes = await client.query(
    `SELECT DISTINCT e.site_code
       FROM sc500_enrollments e
      WHERE e.user_code = $1
         OR e.person_id IN (SELECT id FROM site_people WHERE user_code = $1)`,
    [uc],
  );
  const siteCodes = (sitesRes.rows ?? []).map((r) => Number(r.site_code)).filter((n) => Number.isSafeInteger(n) && n > 0).sort((a, b) => a - b);
  let revokedEnrollments = 0;
  for (const sc of siteCodes) {
    await client.query(`SELECT pg_advisory_xact_lock(hashtext($1))`, [`sc500_enroll:${sc}`]);
    const setCols = anonymize
      ? `is_active = FALSE, revoked_at = COALESCE(revoked_at, NOW()), display_name = NULL, user_code = NULL, totp_secret_enc = NULL, version = nextval(pg_get_serial_sequence('sc500_enrollments', 'version')), updated_at = NOW()`
      : `is_active = FALSE, revoked_at = COALESCE(revoked_at, NOW()), version = nextval(pg_get_serial_sequence('sc500_enrollments', 'version')), updated_at = NOW()`;
    const upd = await client.query(
      `UPDATE sc500_enrollments
          SET ${setCols}
        WHERE site_code = $1
          AND (is_active = TRUE OR $3::BOOLEAN = TRUE)
          AND (user_code = $2 OR person_id IN (SELECT id FROM site_people WHERE user_code = $2 AND site_code = $1))`,
      [sc, uc, anonymize],
    );
    revokedEnrollments += Number(upd?.rowCount ?? 0);
    await client.query(
      `UPDATE access_cards
          SET is_active = FALSE, revoked_at = NOW(), updated_at = NOW()
        WHERE site_code = $1 AND is_active = TRUE
          AND person_id IN (SELECT id FROM site_people WHERE user_code = $2 AND site_code = $1)`,
      [sc, uc],
    );
  }
  if (anonymize) {
    await client.query(`UPDATE sc500_bridge_events SET user_code = NULL WHERE user_code = $1`, [uc]);
    await client.query(`UPDATE sc500_bridge_commands SET requested_by = NULL WHERE requested_by = $1`, [uc]);
  }
  return { sites: siteCodes, revokedEnrollments };
}

export async function bumpSc500EnrollmentForCardChange(dbOrClient, { siteCode, personId, ensureEnrollment = false }) {
  const sc = Number(siteCode);
  const pid = Number(personId);
  if (!Number.isSafeInteger(sc) || sc <= 0 || !Number.isSafeInteger(pid) || pid <= 0) return false;
  if (!(await isModuleActiveOnPlatform(SC500_ACCESS_MODULE))) return false;
  const useTx = dbOrClient === pool;
  if (useTx) {
    const preCheck = await pool.query(
      `SELECT enabled FROM site_modules WHERE site_code = $1 AND module_code = $2 LIMIT 1`,
      [sc, SC500_ACCESS_MODULE],
    );
    if (preCheck.rows?.[0]?.enabled !== true) {
      return false;
    }
  }
  const client = useTx ? await pool.connect() : dbOrClient;
  try {
    if (useTx) await client.query('BEGIN');
    if (!useTx) {
      const modRes = await client.query(
        `SELECT enabled FROM site_modules WHERE site_code = $1 AND module_code = $2 LIMIT 1`,
        [sc, SC500_ACCESS_MODULE],
      );
      if (modRes.rows?.[0]?.enabled !== true) {
        return false;
      }
    }
    // Lock site_people BEFORE advisory lock to match card/people lock ordering.
    let prePerson = null;
    if (ensureEnrollment) {
      const pPre = await client.query(
        `SELECT user_code, full_name FROM site_people WHERE id = $1 AND site_code = $2 AND is_active = TRUE LIMIT 1 FOR KEY SHARE`,
        [pid, sc],
      );
      prePerson = pPre.rows?.[0] || null;
    }
    await client.query(`SELECT pg_advisory_xact_lock(hashtext($1))`, [`sc500_enroll:${sc}`]);
    const upd = await client.query(
      `UPDATE sc500_enrollments
          SET version = nextval(pg_get_serial_sequence('sc500_enrollments', 'version')),
              updated_at = NOW()
        WHERE site_code = $1 AND person_id = $2 AND is_active = TRUE
        RETURNING id`,
      [sc, pid],
    );
    if (upd.rows?.[0]) {
      if (useTx) await client.query('COMMIT');
      return true;
    }
    if (!ensureEnrollment || !prePerson) {
      if (useTx) await client.query('COMMIT');
      return false;
    }
    const nextIdRes = await client.query(
      `SELECT COALESCE(MAX(enrollid), 0) + 1 AS next_id FROM sc500_enrollments WHERE site_code = $1`,
      [sc],
    );
    const enrollid = Number(nextIdRes.rows[0].next_id);
    const secretEnc = encryptSc500Secret(randomBytes(20).toString('hex'));
    await client.query(
      `INSERT INTO sc500_enrollments (site_code, person_id, user_code, enrollid, kind, display_name, totp_secret_enc, valid_from)
       VALUES ($1, $2, $3, $4, 'resident', $5, $6, NOW())`,
      [sc, pid, prePerson.user_code, enrollid, prePerson.full_name, secretEnc],
    );
    if (useTx) await client.query('COMMIT');
    return true;
  } catch (error) {
    if (useTx) await client.query('ROLLBACK').catch(() => {});
    throw error;
  } finally {
    if (useTx) client.release();
  }
}

export async function enrichDoorsWithSc500Status(
  doors,
  db = pool,
  { isPlatformActive = isModuleActiveOnPlatform, nowMs = Date.now() } = {},
) {
  if (!Array.isArray(doors) || doors.length === 0) {
    return doors;
  }
  if (!(await isPlatformActive(SC500_ACCESS_MODULE))) {
    return doors;
  }
  const doorIds = [...new Set(
    doors
      .map((d) => Number(d?.id))
      .filter((n) => Number.isSafeInteger(n) && n > 0),
  )];
  if (doorIds.length === 0) {
    return doors;
  }
  const res = await db.query(
    `SELECT bd.door_id, bd.local_uid, bd.local_ip, bd.last_seen_at,
            b.last_seen_at AS bridge_last_seen_at
       FROM sc500_bridge_devices bd
       INNER JOIN sc500_bridges b ON b.id = bd.bridge_id
       INNER JOIN site_modules sm ON sm.site_code = bd.site_code AND sm.module_code = $2 AND sm.enabled = TRUE
      WHERE bd.door_id = ANY($1::int[])
        AND bd.is_active = TRUE
        AND b.is_active = TRUE
      ORDER BY b.last_seen_at DESC NULLS LAST, bd.last_seen_at DESC NULLS LAST, bd.id ASC`,
    [doorIds, SC500_ACCESS_MODULE],
  );
  const byDoor = new Map();
  for (const row of res.rows ?? []) {
    const did = Number(row.door_id);
    if (!byDoor.has(did)) {
      byDoor.set(did, row);
    }
  }
  if (byDoor.size === 0) {
    return doors;
  }
  return doors.map((door) => {
    const m = byDoor.get(Number(door?.id));
    if (!m) return door;
    const online = isFreshTimestamp(m.bridge_last_seen_at, nowMs)
      && isFreshTimestamp(m.last_seen_at, nowMs);
    return {
      ...door,
      sc500_local_uid: m.local_uid,
      sc500_online: online,
      hw: 'sc500d',
      ...(!door.assigned_device_local_ip && m.local_ip ? { sc500_local_ip: m.local_ip } : {}),
    };
  });
}

// --- F5: Uzaktan Açma Yönlendirmesi (K6 — çift pulse yok, BRIDGE_OFFLINE) ---

export async function resolveSc500RemoteTargetForDoor(
  { siteCode, doorId, allowLocal = true, userCode = null },
  db = pool,
  { isPlatformActive = isModuleActiveOnPlatform, nowMs = Date.now() } = {},
) {
  const sc = Number(siteCode);
  const did = Number(doorId);
  if (!Number.isSafeInteger(sc) || sc <= 0 || !Number.isSafeInteger(did) || did <= 0) {
    return null;
  }
  if (!(await isPlatformActive(SC500_ACCESS_MODULE))) {
    return null;
  }

  const res = await db.query(
    `SELECT bd.bridge_id, bd.device_sn, bd.local_uid, bd.local_ip, bd.local_control_token_enc, bd.last_seen_at,
            b.last_seen_at AS bridge_last_seen_at
       FROM sc500_bridge_devices bd
       INNER JOIN sc500_bridges b ON b.id = bd.bridge_id
       INNER JOIN site_modules sm ON sm.site_code = bd.site_code AND sm.module_code = $3 AND sm.enabled = TRUE
      WHERE bd.site_code = $1
        AND bd.door_id = $2
        AND bd.is_active = TRUE
        AND b.is_active = TRUE
      ORDER BY b.last_seen_at DESC NULLS LAST, bd.last_seen_at DESC NULLS LAST, bd.id ASC
      LIMIT 1`,
    [sc, did, SC500_ACCESS_MODULE],
  );
  const row = res.rows?.[0];
  if (!row) {
    return null;
  }

  const token = allowLocal === true ? safeDecrypt(row.local_control_token_enc) : null;
  const bridgeOnline = isFreshTimestamp(row.bridge_last_seen_at, nowMs);
  const deviceOnline = bridgeOnline && isFreshTimestamp(row.last_seen_at, nowMs);
  const localIp = row.local_ip ?? null;
  const localControl = {
    token,
    ip: localIp,
    port: 8765,
    available: allowLocal === true && Boolean(token),
  };

  const parsedUserCode = Number(userCode);
  if (allowLocal === true && token && Number.isSafeInteger(parsedUserCode) && parsedUserCode > 0) {
    localControl.proto = 3;
    localControl.user_code = parsedUserCode;
    localControl.user_key = deriveLocalV3UserKey(token, parsedUserCode);
  }

  return {
    bridgeId: Number(row.bridge_id),
    deviceSn: row.device_sn,
    deviceUid: row.local_uid,
    localIp,
    lastSeenAt: isoOrNull(row.last_seen_at),
    bridgeOnline,
    online: deviceOnline,
    localControl,
  };
}

export async function dispatchSc500RemoteOpen(
  { siteCode, doorId, target, authUser, requestId = null, triggerType = 'sc500_remote' },
  { db = pool, enqueue = enqueueBridgeCommand } = {},
) {
  if (!target || target.bridgeOnline !== true) {
    throw new PlatformError(503, 'BRIDGE_OFFLINE', 'SC500D yerel köprüsü çevrimdışı.');
  }
  if (target.online === false) {
    throw new PlatformError(409, 'DEVICE_OFFLINE', 'SC500D cihazı çevrimdışı.');
  }
  const resolvedRequestId = parseRequestId(requestId) || randomUUID();
  const { command, duplicate } = await enqueue(
    {
      siteCode: Number(siteCode),
      bridgeId: target.bridgeId,
      requestId: resolvedRequestId,
      action: 'open_door',
      deviceSn: target.deviceSn,
      payload: {
        door_num: 1,
        source: 'remote_bridge',
        trigger_type: triggerType,
        reason: `remote_app door=${Number(doorId)}`,
      },
      ttlSec: 10,
      requestedBy: actorFromAuthUser(authUser).userCode,
    },
    db,
  );
  return {
    command,
    duplicate,
    requestId: resolvedRequestId,
    deviceStatus: {
      device_uid: target.deviceUid,
      mqtt_connected: false,
      local_ip: target.localIp,
      local_control_port: 8765,
      local_control_available: target.localControl.available,
      online: target.online,
      hw: 'sc500d',
      last_seen_at: target.lastSeenAt,
      local_control: target.localControl,
    },
  };
}
