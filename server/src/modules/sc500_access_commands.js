// SC500D Geçiş Terminali (F1): HTTPS Long-Polling komut kuyruğu.
// Sıfır yeni npm paketi, Nginx WebSocket değişikliği yok, 1.9 GiB VPS RAM dostu.
// Komut eklendiğinde EventEmitter ile bekleyen köprü bağlantısı <100 ms içinde uyandırılır.

import { EventEmitter } from 'node:events';
import { pool } from '../db.js';
import { PlatformError } from './errors.js';
import {
  COMMAND_ACTIONS,
  DEFAULT_COMMAND_TTL_SEC,
  DEFAULT_COMMAND_WAIT_SEC,
  MAX_COMMAND_WAIT_SEC,
  conflictError,
  invalidField,
  parseCommandResultBody,
  parseRequestId,
} from './sc500_access_common.js';

const CLAIM_LIMIT = 10;
const wakeEmitter = new EventEmitter();
wakeEmitter.setMaxListeners(0);

function eventName(bridgeId) {
  return `wake:${Number(bridgeId)}`;
}

export function notifyBridgeWake(bridgeId) {
  wakeEmitter.emit(eventName(bridgeId));
}

function mapCommandRow(row) {
  return {
    id: Number(row.id),
    request_id: row.request_id,
    action: row.action,
    device_sn: row.device_sn ?? null,
    payload: row.payload ?? {},
    status: row.status,
    issued_at: row.created_at instanceof Date ? row.created_at.toISOString() : row.created_at,
    expires_at: row.expires_at instanceof Date ? row.expires_at.toISOString() : row.expires_at,
  };
}

export async function expireStaleBridgeCommands(bridgeId, db = pool) {
  const res = await db.query(
    `UPDATE sc500_bridge_commands
        SET status = 'expired', completed_at = NOW()
      WHERE bridge_id = $1 AND status IN ('pending', 'running') AND expires_at <= NOW()`,
    [bridgeId],
  );
  return res.rowCount ?? 0;
}

export async function enqueueBridgeCommand({
  siteCode,
  bridgeId,
  requestId,
  action,
  deviceSn = null,
  payload = {},
  ttlSec = DEFAULT_COMMAND_TTL_SEC,
  requestedBy = null,
}, db = pool) {
  const reqId = parseRequestId(requestId);
  if (!reqId) throw invalidField('request_id geçersiz.');
  if (!COMMAND_ACTIONS.includes(action)) throw invalidField('Geçersiz komut eylemi.');
  const safeTtl = Math.min(Math.max(Math.floor(Number(ttlSec) || DEFAULT_COMMAND_TTL_SEC), 1), 60);

  const inserted = await db.query(
    `INSERT INTO sc500_bridge_commands (site_code, bridge_id, request_id, action, device_sn, payload, expires_at, requested_by)
     VALUES ($1, $2, $3, $4, $5, $6::jsonb, NOW() + make_interval(secs => $7), $8)
     ON CONFLICT (bridge_id, request_id) DO NOTHING
     RETURNING id, request_id, action, device_sn, payload, status, created_at, expires_at`,
    [siteCode, bridgeId, reqId, action, deviceSn, JSON.stringify(payload ?? {}), safeTtl, requestedBy],
  );
  if (inserted.rows?.[0]) {
    notifyBridgeWake(bridgeId);
    return { command: mapCommandRow(inserted.rows[0]), duplicate: false };
  }
  const existing = await db.query(
    `SELECT id, request_id, action, device_sn, payload, status, created_at, expires_at
       FROM sc500_bridge_commands
      WHERE bridge_id = $1 AND request_id = $2
      LIMIT 1`,
    [bridgeId, reqId],
  );
  return { command: existing.rows?.[0] ? mapCommandRow(existing.rows[0]) : null, duplicate: true };
}

export async function claimPendingCommands(bridgeId, db = pool) {
  await expireStaleBridgeCommands(bridgeId, db);
  const claimed = await db.query(
    `UPDATE sc500_bridge_commands
        SET status = 'running', picked_at = NOW()
      WHERE id IN (
        SELECT id FROM sc500_bridge_commands
         WHERE bridge_id = $1 AND status = 'pending' AND expires_at > NOW()
         ORDER BY id ASC
         LIMIT $2
         FOR UPDATE SKIP LOCKED
      )
      RETURNING id, request_id, action, device_sn, payload, status, created_at, expires_at`,
    [bridgeId, CLAIM_LIMIT],
  );
  return (claimed.rows ?? [])
    .sort((a, b) => Number(a.id) - Number(b.id))
    .map(mapCommandRow);
}

/**
 * HTTPS Long-Polling bekleme: önce bekleyen komut var mı bakar; yoksa en fazla `timeoutSec` (1..25 sn)
 * boyunca uyandırma sinyali veya istek iptali (`signal`) bekler. Listener sızıntısı olmaz.
 */
export async function waitForBridgeCommands(bridgeId, { timeoutSec = DEFAULT_COMMAND_WAIT_SEC, signal = null, db = pool } = {}) {
  const safeTimeout = Math.min(Math.max(Number(timeoutSec) || DEFAULT_COMMAND_WAIT_SEC, 1), MAX_COMMAND_WAIT_SEC);
  const evt = eventName(bridgeId);
  let wokeDuringClaim = false;
  const onEarlyWake = () => {
    wokeDuringClaim = true;
  };
  wakeEmitter.once(evt, onEarlyWake);
  let immediate;
  try {
    immediate = await claimPendingCommands(bridgeId, db);
  } finally {
    wakeEmitter.removeListener(evt, onEarlyWake);
  }
  if (immediate.length > 0) return immediate;
  if (signal?.aborted) return [];
  if (wokeDuringClaim) {
    return claimPendingCommands(bridgeId, db);
  }

  const woke = await new Promise((resolve) => {
    let settled = false;
    let timer = null;

    const cleanup = (didWake) => {
      if (settled) return;
      settled = true;
      if (timer) clearTimeout(timer);
      wakeEmitter.removeListener(evt, onWake);
      signal?.removeEventListener('abort', onAbort);
      resolve(didWake);
    };
    const onWake = () => cleanup(true);
    const onAbort = () => cleanup(false);

    wakeEmitter.once(evt, onWake);
    signal?.addEventListener('abort', onAbort, { once: true });
    timer = setTimeout(() => cleanup(false), safeTimeout * 1000);
    timer.unref?.();
  });

  if (!woke || signal?.aborted) return [];
  return claimPendingCommands(bridgeId, db);
}

export async function completeBridgeCommand(bridge, rawId, body, db = pool) {
  const cmdId = Number(rawId);
  if (!Number.isSafeInteger(cmdId) || cmdId <= 0) {
    throw new PlatformError(404, 'COMMAND_NOT_FOUND', 'Komut bulunamadı.');
  }
  const parsed = parseCommandResultBody(body);
  const found = await db.query(
    `SELECT id, status FROM sc500_bridge_commands
      WHERE id = $1 AND bridge_id = $2 AND site_code = $3
      LIMIT 1`,
    [cmdId, bridge.id, bridge.siteCode],
  );
  const row = found.rows?.[0];
  if (!row) {
    throw new PlatformError(404, 'COMMAND_NOT_FOUND', 'Komut bulunamadı.');
  }
  if (row.status === 'done' || row.status === 'failed') {
    return { ok: true, duplicate: true };
  }
  if (row.status === 'expired') {
    throw conflictError('COMMAND_EXPIRED', 'Komutun süresi dolmuş.');
  }
  const upd = await db.query(
    `UPDATE sc500_bridge_commands
        SET status = $2, result = $3::jsonb, completed_at = NOW()
      WHERE id = $1 AND bridge_id = $4 AND status IN ('pending', 'running')
      RETURNING id`,
    [cmdId, parsed.status, parsed.result === null ? null : JSON.stringify(parsed.result), bridge.id],
  );
  if (!upd.rows?.[0]) {
    const again = await db.query(
      `SELECT status FROM sc500_bridge_commands WHERE id = $1 AND bridge_id = $2 LIMIT 1`,
      [cmdId, bridge.id],
    );
    if (again.rows?.[0]?.status === 'expired') {
      throw conflictError('COMMAND_EXPIRED', 'Komutun süresi dolmuş.');
    }
    return { ok: true, duplicate: true };
  }
  return { ok: true, duplicate: false };
}
