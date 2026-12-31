// SC500D Geçiş Terminali (F1) ortak sabitler, şifreleme, anahtar doğrulama ve giriş ayrıştırıcılar.
// Saf modül: DB/ağ bağımlılığı yoktur; birim testlerinde doğrudan sınanır.

import { createCipheriv, createDecipheriv, createHash, createHmac, randomBytes, timingSafeEqual } from 'node:crypto';
import { PlatformError } from './errors.js';

export const SC500_ACCESS_MODULE = 'sc500_access';
export const SC500_SCHEMA_VERSION = 1;
export const MAX_BATCH_EVENTS = 200;
export const MAX_BRIDGE_BODY_BYTES = 262144;
export const MAX_MANAGER_BODY_BYTES = 8192;
export const DEFAULT_SYNC_LIMIT = 500;
export const MAX_SYNC_LIMIT = 1000;
export const DEFAULT_COMMAND_WAIT_SEC = 25;
export const MAX_COMMAND_WAIT_SEC = 25;
export const DEFAULT_COMMAND_TTL_SEC = 10;

export const EVENT_KINDS = Object.freeze(['card', 'qr', 'qrcode', 'pin', 'face', 'app_local', 'remote', 'nfc_tap_local', 'nfc_tap_remote', 'punch', 'opendoor']);
export const COMMAND_ACTIONS = Object.freeze(['open_door', 'sync_now', 'ping']);
export const COMMAND_TERMINAL_STATUSES = Object.freeze(['done', 'failed']);

const BRIDGE_UID_RE = /^[A-Za-z0-9_-]{3,64}$/;
const LOCAL_UID_RE = /^[0-9A-Z_-]{4,32}$/;
const BRIDGE_KEY_RE = /^(\d+)\.([0-9a-f]{48})$/i;
const REQUEST_ID_RE = /^[A-Za-z0-9._:-]{1,128}$/;

export const moduleDisabled = () =>
  new PlatformError(403, 'MODULE_DISABLED', 'SC500D Geçiş Terminali modülü kapalı.', { module: SC500_ACCESS_MODULE });
export const invalidBridgeKey = () =>
  new PlatformError(401, 'INVALID_BRIDGE_KEY', 'Geçersiz veya iptal edilmiş köprü anahtarı.');
export const bridgeNotFound = () =>
  new PlatformError(404, 'BRIDGE_NOT_FOUND', 'Köprü bulunamadı veya erişiminiz yok.');
export const doorNotFound = () =>
  new PlatformError(404, 'DOOR_NOT_FOUND', 'Kapı bu sitede bulunamadı.');
export const personNotFound = () =>
  new PlatformError(404, 'PERSON_NOT_FOUND', 'Kişi bu sitede bulunamadı.');
export const invalidField = (message, code = 'INVALID_BODY') => new PlatformError(400, code, message);
export const bodyTooLarge = () => new PlatformError(413, 'BODY_TOO_LARGE', 'İstek gövdesi çok büyük.');
export const conflictError = (code, message) => new PlatformError(409, code, message);
export const accountDeleted = () => new PlatformError(401, 'ACCOUNT_DELETED', 'Bu hesap silinmiş.');

// --- AES-256-GCM Şifreleme (TOTP sırrı ve yerel kontrol token'ı) ---

function sc500CipherKeyFrom(secret) {
  return createHash('sha256').update(`sc500-secret-v1:${secret}`).digest();
}

function sc500CipherKey() {
  const secret = process.env.SC500_SECRET_KEY || process.env.JWT_SECRET || '';
  if (!secret) {
    throw new Error('SC500 şifrelemesi için SC500_SECRET_KEY veya JWT_SECRET gerekli.');
  }
  return sc500CipherKeyFrom(secret);
}

export function encryptSc500Secret(plain) {
  const text = String(plain ?? '');
  if (!text) return null;
  const iv = randomBytes(12);
  const cipher = createCipheriv('aes-256-gcm', sc500CipherKey(), iv);
  const enc = Buffer.concat([cipher.update(text, 'utf8'), cipher.final()]);
  const tag = cipher.getAuthTag();
  return `v1:${iv.toString('base64')}:${tag.toString('base64')}:${enc.toString('base64')}`;
}

export function decryptSc500Secret(stored) {
  if (!stored || typeof stored !== 'string') return null;
  const parts = stored.split(':');
  if (parts.length !== 4 || parts[0] !== 'v1') {
    throw new Error('Desteklenmeyen SC500 şifreli veri biçimi.');
  }
  const [, ivB64, tagB64, dataB64] = parts;
  const iv = Buffer.from(ivB64, 'base64');
  const tag = Buffer.from(tagB64, 'base64');
  const enc = Buffer.from(dataB64, 'base64');

  const tryDecrypt = (key) => {
    const decipher = createDecipheriv('aes-256-gcm', key, iv);
    decipher.setAuthTag(tag);
    return Buffer.concat([decipher.update(enc), decipher.final()]).toString('utf8');
  };

  try {
    return tryDecrypt(sc500CipherKey());
  } catch (primaryErr) {
    const previous = String(process.env.SC500_SECRET_KEY_PREVIOUS || '').trim();
    if (!previous) {
      throw primaryErr;
    }
    for (const candidate of previous.split(',').map((s) => s.trim()).filter(Boolean)) {
      try {
        return tryDecrypt(sc500CipherKeyFrom(candidate));
      } catch {
        // try next candidate
      }
    }
    throw primaryErr;
  }
}

// --- Köprü Anahtarı Üretimi ve Doğrulaması ---

export function hashBridgeSecret(secret) {
  return createHash('sha256').update(String(secret)).digest('hex');
}

export function generateBridgeKey() {
  const secret = randomBytes(24).toString('hex');
  return {
    secret,
    hash: hashBridgeSecret(secret),
    last4: secret.slice(-4),
  };
}

export function formatBridgeKey(bridgeId, secret) {
  return `${bridgeId}.${secret}`;
}

export function parseBridgeKey(raw) {
  if (typeof raw !== 'string') return null;
  const match = BRIDGE_KEY_RE.exec(raw.trim());
  if (!match) return null;
  const id = Number(match[1]);
  if (!Number.isSafeInteger(id) || id <= 0) return null;
  return { id, secret: match[2].toLowerCase() };
}

export function bridgeKeyFromHeaders(headers = {}) {
  const xKey = headers['x-bridge-key'];
  if (typeof xKey === 'string' && xKey.trim()) return xKey.trim();
  const auth = headers.authorization;
  if (typeof auth === 'string') {
    const match = /^Bearer\s+(.+)$/i.exec(auth.trim());
    if (match) return match[1].trim();
  }
  return null;
}

export function bridgeKeyMatches(secret, storedHash) {
  if (typeof secret !== 'string' || typeof storedHash !== 'string' || storedHash.length !== 64) {
    return false;
  }
  const actual = Buffer.from(hashBridgeSecret(secret.toLowerCase()), 'hex');
  const expected = Buffer.from(storedHash, 'hex');
  if (actual.length !== expected.length) return false;
  return timingSafeEqual(actual, expected);
}

// --- Sanal LOCALCTRL UID & Doğrulayıcılar ---

export function sanitizeLocalUid(raw) {
  if (typeof raw !== 'string') return null;
  const cleaned = raw
    .trim()
    .toUpperCase()
    .replace(/\s+/g, '_')
    .replace(/[^0-9A-Z_-]/g, '');
  if (!LOCAL_UID_RE.test(cleaned)) return null;
  return cleaned;
}

export function parseBridgeUid(raw) {
  if (typeof raw !== 'string') return null;
  const trimmed = raw.trim();
  return BRIDGE_UID_RE.test(trimmed) ? trimmed : null;
}

export function parseRequestId(raw) {
  if (typeof raw !== 'string') return null;
  const trimmed = raw.trim();
  return REQUEST_ID_RE.test(trimmed) ? trimmed : null;
}

export function parseIsoOrNull(raw) {
  if (raw === undefined || raw === null || raw === '') return null;
  const str = String(raw).trim();
  if (!str) return null;
  const parsed = Date.parse(str);
  if (Number.isNaN(parsed)) return null;
  return new Date(parsed).toISOString();
}

export function parseCreateBridgeBody(body = {}) {
  const bridgeUid = parseBridgeUid(body.bridge_uid);
  if (!bridgeUid) {
    throw invalidField('bridge_uid 3-64 karakter olmalı (harf, rakam, _, -).');
  }
  const name = typeof body.name === 'string' ? body.name.trim() : '';
  if (name.length < 1 || name.length > 80) {
    throw invalidField('Köprü adı 1-80 karakter olmalı.');
  }
  return { bridgeUid, name };
}

export function parseUpsertDeviceBody(body = {}) {
  const deviceSn = typeof body.device_sn === 'string' ? body.device_sn.trim() : '';
  if (deviceSn.length < 1 || deviceSn.length > 80) {
    throw invalidField('device_sn 1-80 karakter olmalı.');
  }
  const localUid = sanitizeLocalUid(body.local_uid || deviceSn);
  if (!localUid) {
    throw invalidField('local_uid 4-32 karakter olmalı (A-Z, 0-9, _, -).');
  }
  let doorId = null;
  if (body.door_id !== undefined && body.door_id !== null && body.door_id !== '') {
    const parsed = Number(body.door_id);
    if (!Number.isSafeInteger(parsed) || parsed <= 0) {
      throw invalidField('door_id pozitif bir tam sayı olmalı.');
    }
    doorId = parsed;
  }
  const localIp = typeof body.local_ip === 'string' && body.local_ip.trim() ? body.local_ip.trim().slice(0, 64) : null;
  const isActive = body.is_active === undefined ? true : Boolean(body.is_active);
  const rotateLocalToken = body.rotate_local_token === true;
  return { deviceSn, localUid, doorId, localIp, isActive, rotateLocalToken };
}

export function parseEnrollmentBody(body = {}) {
  let personId = null;
  if (body.person_id !== undefined && body.person_id !== null && body.person_id !== '') {
    const parsed = Number(body.person_id);
    if (!Number.isSafeInteger(parsed) || parsed <= 0) {
      throw invalidField('person_id pozitif bir tam sayı olmalı.');
    }
    personId = parsed;
  }
  const kind = body.kind === 'guest' ? 'guest' : 'resident';
  if (kind === 'resident' && personId === null) {
    throw invalidField('Sakin kaydı için person_id zorunludur.');
  }
  const displayName = typeof body.display_name === 'string' && body.display_name.trim()
    ? body.display_name.trim().slice(0, 80)
    : null;
  let validFrom = new Date().toISOString();
  if (body.valid_from !== undefined && body.valid_from !== null && String(body.valid_from).trim() !== '') {
    const parsedFrom = parseIsoOrNull(body.valid_from);
    if (!parsedFrom) {
      throw invalidField('valid_from geçerli bir ISO-8601 tarih olmalıdır.');
    }
    validFrom = parsedFrom;
  }
  let validTo = null;
  if (body.valid_to !== undefined && body.valid_to !== null && String(body.valid_to).trim() !== '') {
    const parsedTo = parseIsoOrNull(body.valid_to);
    if (!parsedTo) {
      throw invalidField('valid_to geçerli bir ISO-8601 tarih olmalıdır.');
    }
    validTo = parsedTo;
  }
  if (validTo !== null && Date.parse(validTo) <= Date.parse(validFrom)) {
    throw invalidField('valid_to, valid_from tarihinden sonra olmalıdır.');
  }
  let maxUses = null;
  if (body.max_uses !== undefined && body.max_uses !== null && body.max_uses !== '') {
    const parsed = Number(body.max_uses);
    if (!Number.isSafeInteger(parsed) || parsed <= 0) {
      throw invalidField('max_uses pozitif bir tam sayı olmalı.');
    }
    maxUses = parsed;
  }
  const rotateTotpSecret = body.rotate_totp_secret === true;
  return { personId, kind, displayName, validFrom, validTo, maxUses, rotateTotpSecret };
}

export function parseHeartbeatBody(body = {}) {
  const appVersion = typeof body.app_version === 'string' ? body.app_version.trim().slice(0, 40) : null;
  const pendingLogs = Number.isFinite(Number(body.pending_logs)) && Number(body.pending_logs) >= 0
    ? Math.floor(Number(body.pending_logs))
    : 0;
  const clockSkewSec = Number.isFinite(Number(body.clock_skew_sec)) ? Number(body.clock_skew_sec) : null;
  const devices = Array.isArray(body.devices)
    ? body.devices.slice(0, 50).map((d) => ({
      sn: typeof d?.sn === 'string' ? d.sn.trim().slice(0, 80) : '',
      online: d?.online === true,
      local_ip: typeof d?.local_ip === 'string' ? d.local_ip.trim().slice(0, 64) : null,
      clock_skew_sec: Number.isFinite(Number(d?.clock_skew_sec)) ? Number(d.clock_skew_sec) : null,
    })).filter((d) => d.sn.length > 0)
    : [];
  const status = {
    pending_logs: pendingLogs,
    clock_skew_sec: clockSkewSec,
    devices,
    disk_free_mb: Number.isFinite(Number(body.disk_free_mb)) ? Math.floor(Number(body.disk_free_mb)) : null,
    reported_at: new Date().toISOString(),
  };
  return { appVersion, devices, status };
}

export function parseBatchEventsBody(body = {}) {
  const raw = body?.events;
  if (!Array.isArray(raw)) {
    throw invalidField('events dizisi zorunludur.');
  }
  if (raw.length > MAX_BATCH_EVENTS) {
    throw invalidField(`Tek seferde en fazla ${MAX_BATCH_EVENTS} olay gönderilebilir.`);
  }
  const events = raw.map((item, idx) => {
    if (!item || typeof item !== 'object' || Array.isArray(item)) {
      throw invalidField(`events[${idx}] geçersiz nesne.`);
    }
    const eventUid = typeof item.event_uid === 'string' ? item.event_uid.trim() : '';
    if (!eventUid || eventUid.length > 128) {
      throw invalidField(`events[${idx}].event_uid zorunludur (1-128 karakter).`);
    }
    const deviceSn = typeof item.sn === 'string'
      ? item.sn.trim()
      : (typeof item.device_sn === 'string' ? item.device_sn.trim() : '');
    if (!deviceSn || deviceSn.length > 80) {
      throw invalidField(`events[${idx}].sn zorunludur.`);
    }
    const kind = typeof item.kind === 'string' ? item.kind.trim().toLowerCase().slice(0, 32) : 'punch';
    const eventTime = parseIsoOrNull(item.event_time);
    const pcReceivedAt = parseIsoOrNull(item.pc_received_at);
    const enrollid = Number.isSafeInteger(Number(item.enrollid)) && Number(item.enrollid) > 0 ? Number(item.enrollid) : null;
    const userCode = Number.isSafeInteger(Number(item.user_code)) && Number(item.user_code) > 0 ? Number(item.user_code) : null;
    const access = (item.access === 1 || item.access === true || item.access === '1') ? 1 : 0;
    const source = typeof item.source === 'string' && item.source.trim() ? item.source.trim().toLowerCase().slice(0, 40) : null;
    const detail = item.detail && typeof item.detail === 'object' && !Array.isArray(item.detail)
      ? item.detail
      : (typeof item.detail === 'string' && item.detail.trim() ? { text: item.detail.trim().slice(0, 300) } : null);
    return {
      eventUid,
      deviceSn,
      kind,
      eventTime,
      pcReceivedAt,
      enrollid,
      userCode,
      access,
      source,
      detail,
    };
  });
  return events;
}

export function triggerTypeForSc500Event(kind, source) {
  const k = String(kind || '').toLowerCase();
  const s = String(source || '').toLowerCase();
  if (s.includes('nfc_tap_local') || k === 'nfc_tap_local') return 'sc500_nfc_tap_local';
  if (s.includes('nfc_tap_remote') || k === 'nfc_tap_remote') return 'sc500_nfc_tap_remote';
  if (s.includes('app_local') || k === 'app_local') return 'sc500_app_local';
  if (s.includes('remote') || k === 'remote' || k === 'opendoor') return 'sc500_remote';
  if (k === 'qr' || k === 'qrcode') return 'sc500_qr';
  if (k === 'pin') return 'sc500_pin';
  return 'sc500_card';
}

export function parseCommandResultBody(body = {}) {
  const status = typeof body.status === 'string' ? body.status.trim().toLowerCase() : '';
  if (!COMMAND_TERMINAL_STATUSES.includes(status)) {
    throw invalidField('status yalnızca "done" veya "failed" olabilir.');
  }
  const result = body.result && typeof body.result === 'object' && !Array.isArray(body.result)
    ? body.result
    : null;
  return { status, result };
}

// --- Kişiye Özel GQ1 TOTP QR (F3) ---

export function generateGq1Qr({ secret, siteCode, enrollid, step = null, period = 30, nowMs = Date.now() }) {
  const key = String(secret ?? '');
  if (!key) {
    throw new Error('GQ1 QR üretimi için secret zorunludur.');
  }
  const p = Math.max(1, Math.floor(Number(period) || 30));
  const unixSec = Math.floor(Number(nowMs) / 1000);
  const resolvedStep = step === null || step === undefined ? Math.floor(unixSec / p) : Math.floor(Number(step));
  const payload = `GQ1|${Number(siteCode)}|${Number(enrollid)}|${resolvedStep}`;
  const sig = createHmac('sha256', Buffer.from(key, 'utf8')).update(payload, 'utf8').digest('hex').slice(0, 16).toLowerCase();
  return {
    qr: `${payload}|${sig}`,
    site_code: Number(siteCode),
    enrollid: Number(enrollid),
    step: resolvedStep,
    period: p,
    remaining_sec: p - (unixSec % p),
  };
}

// --- LOCALCTRL_V3 (F4b): Kişiye Özel Türetilmiş Anahtar ve Kullanıcı Kimlikli İmza ---

const LOCAL_V3_USER_CODE_RE = /^[1-9][0-9]{0,11}$/;

export function normalizeLocalV3UserCode(userCode) {
  const str = String(userCode ?? '').trim();
  return LOCAL_V3_USER_CODE_RE.test(str) ? str : null;
}

export function deriveLocalV3UserKey(doorToken, userCode) {
  const token = String(doorToken ?? '');
  const uStr = normalizeLocalV3UserCode(userCode);
  if (!token || !uStr) {
    throw new Error('LOCALCTRL_V3 user_key türetimi için geçerli doorToken ve userCode zorunludur.');
  }
  return createHmac('sha256', Buffer.from(token, 'utf8'))
    .update(`LCv3-user|${uStr}`, 'utf8')
    .digest('hex')
    .toLowerCase();
}

export function computeLocalV3Signature({ userKey, uid, challenge, userCode, action = 'open' }) {
  const key = String(userKey ?? '');
  const uStr = normalizeLocalV3UserCode(userCode);
  const cleanUid = String(uid ?? '').trim().toUpperCase();
  const ch = String(challenge ?? '');
  const act = String(action ?? '').trim().toLowerCase();
  if (!key || !uStr || !cleanUid || !ch || (act !== 'open' && act !== 'pulse')) {
    throw new Error('LOCALCTRL_V3 imza üretimi için geçersiz parametre.');
  }
  const msg = `${act}3|${cleanUid}|${ch}|${uStr}`;
  return createHmac('sha256', Buffer.from(key, 'utf8'))
    .update(msg, 'utf8')
    .digest('hex')
    .toLowerCase();
}
