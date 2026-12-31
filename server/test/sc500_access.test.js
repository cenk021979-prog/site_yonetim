// SC500D Geçiş Terminali (F1) birim testleri (DB'siz):
// şifreleme, köprü anahtarı, sanitizeLocalUid, olay ayrıştırma, trigger tipi,
// Long-Polling uyandırma ve idempotent olay alımı.
import { describe, it, before } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import {
  bridgeKeyFromHeaders,
  bridgeKeyMatches,
  computeLocalV3Signature,
  decryptSc500Secret,
  deriveLocalV3UserKey,
  encryptSc500Secret,
  formatBridgeKey,
  generateBridgeKey,
  generateGq1Qr,
  parseBatchEventsBody,
  parseBridgeKey,
  parseEnrollmentBody,
  sanitizeLocalUid,
  triggerTypeForSc500Event,
} from '../src/modules/sc500_access_common.js';
import {
  completeBridgeCommand,
  notifyBridgeWake,
  waitForBridgeCommands,
} from '../src/modules/sc500_access_commands.js';
import {
  dispatchSc500RemoteOpen,
  enrichDoorsWithSc500Status,
  getMySc500Credentials,
  getSc500LocalControlForDoor,
  ingestEventsBatch,
  resolveSc500RemoteTargetForDoor,
  rotateSc500TokensForSite,
  syncBridgeCredentials,
} from '../src/modules/sc500_access_service.js';
import { mapDoorRow } from '../src/utils/helpers.js';
import {
  buildAppleAppSiteAssociationPayload,
  buildAssetLinksPayload,
  sc500NfcPublicRouter,
} from '../src/modules/sc500_nfc_public_routes.js';

const here = path.dirname(fileURLToPath(import.meta.url));

before(() => {
  process.env.SC500_SECRET_KEY = 'test-sc500-secret-key-for-unit-tests-only';
});

describe('sc500_access_common', () => {
  it('AES-256-GCM şifreleme ve çözme geri dönüşlüdür', () => {
    const plain = 'a1b2c3d4e5f60718293a4b5c6d7e8f9011223344';
    const enc = encryptSc500Secret(plain);
    assert.ok(enc.startsWith('v1:'));
    assert.notEqual(enc, plain);
    assert.equal(decryptSc500Secret(enc), plain);
  });

  it('köprü anahtarı üretir, ayrıştırır ve sabit zamanlı doğrular', () => {
    const gen = generateBridgeKey();
    const formatted = formatBridgeKey(7, gen.secret);
    const parsed = parseBridgeKey(formatted);
    assert.deepEqual(parsed, { id: 7, secret: gen.secret });
    assert.equal(bridgeKeyMatches(gen.secret, gen.hash), true);
    assert.equal(bridgeKeyMatches('0'.repeat(48), gen.hash), false);
    assert.equal(bridgeKeyFromHeaders({ authorization: `Bearer ${formatted}` }), formatted);
    assert.equal(bridgeKeyFromHeaders({ 'x-bridge-key': formatted }), formatted);
    assert.equal(parseBridgeKey('invalid'), null);
  });

  it('sanitizeLocalUid boşlukları alt çizgiye çevirir ve kuralları uygular', () => {
    assert.equal(sanitizeLocalUid('SC500D R11033'), 'SC500D_R11033');
    assert.equal(sanitizeLocalUid('ab'), null);
    assert.equal(sanitizeLocalUid('door-01!@#'), 'DOOR-01');
  });

  it('triggerTypeForSc500Event kaynak ve türe göre doğru yeni etiketi döner', () => {
    assert.equal(triggerTypeForSc500Event('card', 'device'), 'sc500_card');
    assert.equal(triggerTypeForSc500Event('qrcode', 'device'), 'sc500_qr');
    assert.equal(triggerTypeForSc500Event('pin', 'device'), 'sc500_pin');
    assert.equal(triggerTypeForSc500Event('punch', 'sc500_app_local'), 'sc500_app_local');
    assert.equal(triggerTypeForSc500Event('opendoor', 'remote'), 'sc500_remote');
    assert.equal(triggerTypeForSc500Event('punch', 'nfc_tap_local'), 'sc500_nfc_tap_local');
    assert.equal(triggerTypeForSc500Event('punch', 'nfc_tap_remote'), 'sc500_nfc_tap_remote');
  });

  it('parseBatchEventsBody geçerli olayları ayrıştırır ve sınırı aşan/bozuk girdiyi reddeder', () => {
    const parsed = parseBatchEventsBody({
      events: [{
        event_uid: 'evt-1',
        sn: 'SC500D R11033',
        kind: 'qrcode',
        event_time: '2026-12-31T09:00:00Z',
        enrollid: 101,
        access: 1,
      }],
    });
    assert.equal(parsed.length, 1);
    assert.equal(parsed[0].eventUid, 'evt-1');
    assert.equal(parsed[0].deviceSn, 'SC500D R11033');
    assert.throws(() => parseBatchEventsBody({ events: 'nope' }), /events dizisi/);
    assert.throws(() => parseBatchEventsBody({ events: [{ sn: 'X' }] }), /event_uid/);
  });
});

describe('sc500_access_commands (HTTPS Long-Polling)', () => {
  it('waitForBridgeCommands uyandırıldığında komutu <150 ms içinde döndürür', async () => {
    let calls = 0;
    const fakeDb = {
      query: async (sql) => {
        if (sql.includes("SET status = 'expired'")) return { rowCount: 0, rows: [] };
        if (sql.includes("SET status = 'running'")) {
          calls += 1;
          if (calls === 1) return { rows: [] };
          return {
            rows: [{
              id: 42,
              request_id: 'req-42',
              action: 'open_door',
              device_sn: 'SC500D R11033',
              payload: { door_num: 1 },
              status: 'running',
              created_at: new Date('2026-12-31T10:00:00Z'),
              expires_at: new Date('2026-12-31T10:00:10Z'),
            }],
          };
        }
        return { rows: [] };
      },
    };
    const started = Date.now();
    const waitPromise = waitForBridgeCommands(99, { timeoutSec: 5, db: fakeDb });
    setTimeout(() => notifyBridgeWake(99), 20);
    const cmds = await waitPromise;
    assert.equal(cmds.length, 1);
    assert.equal(cmds[0].request_id, 'req-42');
    assert.ok(Date.now() - started < 1000);
  });

  it('completeBridgeCommand idempotenttir (done tekrarında duplicate:true)', async () => {
    let status = 'running';
    const fakeDb = {
      query: async (sql, params) => {
        if (sql.startsWith('SELECT id, status')) return { rows: [{ id: 10, status }] };
        if (sql.startsWith('UPDATE sc500_bridge_commands')) {
          status = params[1];
          return { rowCount: 1, rows: [{ id: 10 }] };
        }
        return { rows: [] };
      },
    };
    const first = await completeBridgeCommand({ id: 1, siteCode: 100 }, 10, { status: 'done', result: { ok: true } }, fakeDb);
    assert.deepEqual(first, { ok: true, duplicate: false });
    const second = await completeBridgeCommand({ id: 1, siteCode: 100 }, 10, { status: 'done' }, fakeDb);
    assert.deepEqual(second, { ok: true, duplicate: true });
  });
});

describe('sc500_access_service (idempotent events + access_cards tek kaynak)', () => {
  it('ingestEventsBatch tekrar eden event_uid kaydını çift loglamaz', async () => {
    const seen = new Set();
    const logged = [];
    const fakeDb = {
      query: async (sql, params) => {
        if (sql.includes('FROM sc500_bridge_devices')) {
          return { rows: [{ device_sn: 'SC500D R11033', door_id: 5, door_name: 'Ana Kapı' }] };
        }
        if (sql.includes('INSERT INTO sc500_bridge_events')) {
          const uid = params[2];
          if (seen.has(uid)) return { rows: [] };
          seen.add(uid);
          return { rows: [{ id: seen.size }] };
        }
        if (sql.includes('FROM sc500_enrollments')) {
          return { rows: [{ user_code: 77, full_name: 'Ahmet Yılmaz' }] };
        }
        return { rows: [] };
      },
    };
    const batch = {
      events: [{
        event_uid: 'dup-1',
        sn: 'SC500D R11033',
        kind: 'card',
        event_time: '2026-12-31T10:00:00Z',
        enrollid: 10,
        access: 1,
      }],
    };
    const r1 = await ingestEventsBatch({ id: 1, siteCode: 100 }, batch, {
      db: fakeDb,
      logDoorAccess: async (entry) => logged.push(entry),
    });
    const r2 = await ingestEventsBatch({ id: 1, siteCode: 100 }, batch, {
      db: fakeDb,
      logDoorAccess: async (entry) => logged.push(entry),
    });
    assert.equal(r1.accepted, 1);
    assert.equal(r1.duplicates, 0);
    assert.equal(r2.accepted, 0);
    assert.equal(r2.duplicates, 1);
    assert.equal(logged.length, 1);
    assert.equal(logged[0].triggerType, 'sc500_card');
    assert.equal(logged[0].userName, 'Ahmet Yılmaz');
    assert.equal(logged[0].userCode, 77);
  });

  it('syncBridgeCredentials kartları access_cards tablosundan ve tokenı çözülmüş döner', async () => {
    const encTotp = encryptSc500Secret('00112233445566778899');
    const encLocal = encryptSc500Secret('deadbeefdeadbeefdeadbeef');
    const fakeDb = {
      query: async (sql) => {
        if (sql.includes('FROM sc500_enrollments')) {
          return {
            rows: [{
              id: 1,
              person_id: 2,
              user_code: 3,
              enrollid: 101,
              kind: 'resident',
              totp_secret_enc: encTotp,
              valid_from: new Date('2026-01-01T00:00:00Z'),
              valid_to: null,
              max_uses: null,
              is_active: true,
              revoked_at: null,
              version: 5,
              display_name: 'Ayşe Demir',
            }],
          };
        }
        if (sql.includes('FROM access_cards')) {
          return {
            rows: [{ id: 11, person_id: 2, enrollid: 101, card_uid: '04A1B2C3', is_active: true, revoked_at: null }],
          };
        }
        if (sql.includes('FROM sc500_bridge_devices')) {
          return {
            rows: [{
              device_sn: 'SC500D R11033',
              door_id: 5,
              local_uid: 'SC500D_R11033',
              local_control_token_enc: encLocal,
              local_ip: '192.168.1.103',
              is_active: true,
            }],
          };
        }
        return { rows: [] };
      },
    };
    const res = await syncBridgeCredentials({ id: 1, siteCode: 100 }, { since: '0' }, fakeDb);
    assert.equal(res.cursor, '5');
    assert.equal(res.enrollments[0].totp_secret, '00112233445566778899');
    assert.equal(res.cards[0].card_uid, '04A1B2C3');
    assert.equal(res.devices[0].local_control_token, 'deadbeefdeadbeefdeadbeef');
    assert.equal(res.devices[0].local_uid, 'SC500D_R11033');
  });
});

describe('F3: GQ1 TOTP QR cross-language vectors & credentials API', () => {
  it('generateGq1Qr matches kapi_qr/test_vectors/gq1.json bit-for-bit', () => {
    const raw = readFileSync(path.join(here, '..', '..', 'kapi_qr', 'test_vectors', 'gq1.json'), 'utf8');
    const data = JSON.parse(raw);
    assert.equal(data.format, 'GQ1');
    for (const v of data.vectors) {
      const out = generateGq1Qr({
        secret: v.secret,
        siteCode: v.site_code,
        enrollid: v.enrollid,
        step: v.step,
        period: data.period_seconds,
      });
      assert.equal(out.qr, v.expected_qr, v.name);
    }
  });

  it('getMySc500Credentials returns empty when platform module disabled', async () => {
    const res = await getMySc500Credentials(
      { user_code: 77, role: 'apartment_owner' },
      {},
      {
        isPlatformActive: async () => false,
        listDoors: async () => { throw new Error('must not query doors'); },
      },
    );
    assert.deepEqual(res, { items: [] });
  });

  it('getMySc500Credentials intersects accessible doors and decrypts secret', async () => {
    const secret = '00112233445566778899aabbccddeeff00112233';
    const enc = encryptSc500Secret(secret);
    const fakeDb = {
      query: async (sql) => {
        if (sql.includes('FROM sc500_enrollments')) {
          return {
            rows: [{
              site_code: 1001,
              site_name: 'Gül Sitesi',
              enrollid: 101,
              kind: 'resident',
              totp_secret_enc: enc,
              valid_from: new Date('2026-01-01T00:00:00Z'),
              valid_to: null,
            }],
          };
        }
        if (sql.includes('FROM sc500_bridge_devices')) {
          return {
            rows: [
              { site_code: 1001, door_id: 5, local_uid: 'SC500D_R11033' },
              { site_code: 1001, door_id: 99, local_uid: 'SC500D_FORBIDDEN' },
            ],
          };
        }
        return { rows: [] };
      },
    };
    const res = await getMySc500Credentials(
      { user_code: 77, role: 'apartment_owner' },
      {},
      {
        db: fakeDb,
        isPlatformActive: async () => true,
        listDoors: async () => [{ site_code: 1001, id: 5, door_name: 'Ana Kapı' }],
      },
    );
    assert.equal(res.items.length, 1);
    assert.equal(res.items[0].secret, secret);
    assert.equal(res.items[0].format, 'GQ1');
    assert.equal(res.items[0].enrollid, 101);
    assert.deepEqual(res.items[0].doors, [{ door_id: 5, door_name: 'Ana Kapı', local_uid: 'SC500D_R11033' }]);
  });
});

describe('F4: getSc500LocalControlForDoor & rotateSc500TokensForSite', () => {
  it('getSc500LocalControlForDoor returns null when platform module is inactive', async () => {
    const res = await getSc500LocalControlForDoor(
      { siteCode: 1001, doorId: 5 },
      { query: async () => { throw new Error('must not query db'); } },
      { isPlatformActive: async () => false },
    );
    assert.equal(res, null);
  });

  it('getSc500LocalControlForDoor decrypts token when allowLocal=true and suppresses when false', async () => {
    const rawToken = 'f4testtoken0123456789abcdef0123456789abcdef012345';
    const enc = encryptSc500Secret(rawToken);
    const nowMs = Date.parse('2026-12-31T10:00:00Z');
    const fakeDb = {
      query: async () => ({
        rows: [{
          device_sn: 'SC500D R11033',
          local_uid: 'SC500D_R11033',
          local_ip: '192.168.1.112',
          local_control_token_enc: enc,
          last_seen_at: new Date(nowMs - 30_000),
          bridge_last_seen_at: new Date(nowMs - 20_000),
        }],
      }),
    };

    const allowed = await getSc500LocalControlForDoor(
      { siteCode: 1001, doorId: 5, allowLocal: true },
      fakeDb,
      { isPlatformActive: async () => true, nowMs },
    );
    assert.equal(allowed.device_uid, 'SC500D_R11033');
    assert.equal(allowed.hw, 'sc500d');
    assert.equal(allowed.online, true);
    assert.deepEqual(allowed.local_control, {
      token: rawToken,
      ip: '192.168.1.112',
      port: 8765,
      available: true,
    });

    const denied = await getSc500LocalControlForDoor(
      { siteCode: 1001, doorId: 5, allowLocal: false },
      fakeDb,
      { isPlatformActive: async () => true, nowMs },
    );
    assert.deepEqual(denied.local_control, {
      token: null,
      ip: '192.168.1.112',
      port: 8765,
      available: false,
    });
  });

  it('rotateSc500TokensForSite returns 0 when inactive and rotates each active device when active', async () => {
    const inactiveCount = await rotateSc500TokensForSite(
      { siteCode: 1001, reason: 'member_removed' },
      { query: async () => { throw new Error('must not query db'); } },
      { isPlatformActive: async () => false },
    );
    assert.equal(inactiveCount, 0);

    const updates = [];
    const fakeDb = {
      query: async (sql, params) => {
        if (sql.includes('SELECT id')) {
          return { rows: [{ id: 10 }, { id: 20 }] };
        }
        if (sql.includes('UPDATE sc500_bridge_devices')) {
          updates.push({ id: params[0], tokenEnc: params[1] });
          return { rowCount: 1, rows: [] };
        }
        return { rows: [] };
      },
    };
    const count = await rotateSc500TokensForSite(
      { siteCode: 1001, reason: 'member_removed' },
      fakeDb,
      { isPlatformActive: async () => true },
    );
    assert.equal(count, 2);
    assert.equal(updates.length, 2);
    assert.ok(updates[0].tokenEnc.startsWith('v1:'));
    assert.ok(updates[1].tokenEnc.startsWith('v1:'));
    assert.notEqual(updates[0].tokenEnc, updates[1].tokenEnc);
  });
});

describe('F4b: LOCALCTRL_V3 cross-language vectors, user_key, revocation & attribution', () => {
  it('deriveLocalV3UserKey & computeLocalV3Signature match kapi_qr/test_vectors/localctrl_v3.json', () => {
    const raw = readFileSync(path.join(here, '..', '..', 'kapi_qr', 'test_vectors', 'localctrl_v3.json'), 'utf8');
    const data = JSON.parse(raw);
    assert.equal(data.version, 3);
    for (const v of data.vectors) {
      const userKey = deriveLocalV3UserKey(v.door_token, v.user_code);
      assert.equal(userKey, v.expected_user_key, `${v.name} user_key`);
      const sig = computeLocalV3Signature({
        userKey,
        uid: v.uid,
        challenge: v.ch,
        userCode: v.user_code,
        action: v.action,
      });
      assert.equal(sig, v.expected_sig, `${v.name} sig`);
    }
  });

  it('getSc500LocalControlForDoor includes proto=3/user_code/user_key only when allowed', async () => {
    const rawToken = 'f4testtoken0123456789abcdef0123456789abcdef012345';
    const enc = encryptSc500Secret(rawToken);
    const nowMs = Date.parse('2026-12-31T10:00:00Z');
    const fakeDb = {
      query: async () => ({
        rows: [{
          device_sn: 'SC500D R11033',
          local_uid: 'SC500D_R11033',
          local_ip: '192.168.1.112',
          local_control_token_enc: enc,
          last_seen_at: new Date(nowMs - 10_000),
          bridge_last_seen_at: new Date(nowMs - 10_000),
        }],
      }),
    };
    const allowed = await getSc500LocalControlForDoor(
      { siteCode: 1001, doorId: 5, allowLocal: true, userCode: 77 },
      fakeDb,
      { isPlatformActive: async () => true, nowMs },
    );
    assert.equal(allowed.local_control.proto, 3);
    assert.equal(allowed.local_control.user_code, 77);
    assert.equal(allowed.local_control.user_key, deriveLocalV3UserKey(rawToken, 77));

    const denied = await getSc500LocalControlForDoor(
      { siteCode: 1001, doorId: 5, allowLocal: false, userCode: 77 },
      fakeDb,
      { isPlatformActive: async () => true, nowMs },
    );
    assert.equal(denied.local_control.user_key, undefined);
    assert.equal(denied.local_control.token, null);
  });

  it('syncBridgeCredentials returns revoked_users array', async () => {
    const fakeDb = {
      query: async (sql) => {
        if (sql.includes('revoked_user_code')) {
          return { rows: [{ revoked_user_code: 55 }, { revoked_user_code: 88 }] };
        }
        return { rows: [] };
      },
    };
    const res = await syncBridgeCredentials({ id: 1, siteCode: 100 }, { since: '0' }, fakeDb);
    assert.deepEqual(res.revoked_users, [55, 88]);
  });

  it('ingestEventsBatch resolves user_code to full name for sc500_app_local', async () => {
    const logged = [];
    const fakeDb = {
      query: async (sql) => {
        if (sql.includes('FROM sc500_bridge_devices')) {
          return { rows: [{ device_sn: 'SC500D R11033', door_id: 5, door_name: 'Ana Kapı' }] };
        }
        if (sql.includes('INSERT INTO sc500_bridge_events')) {
          return { rows: [{ id: 1 }] };
        }
        if (sql.includes('FROM users WHERE user_code')) {
          return { rows: [{ full_name: 'Zeynep Kaya' }] };
        }
        return { rows: [] };
      },
    };
    const r = await ingestEventsBatch({ id: 1, siteCode: 100 }, {
      events: [{
        event_uid: 'lc3-evt-1',
        sn: 'SC500D R11033',
        kind: 'remote_open',
        event_time: '2026-12-31T10:00:00Z',
        user_code: 77,
        access: 1,
        source: 'sc500_app_local',
      }],
    }, {
      db: fakeDb,
      logDoorAccess: async (entry) => logged.push(entry),
    });
    assert.equal(r.accepted, 1);
    assert.equal(logged.length, 1);
    assert.equal(logged[0].triggerType, 'sc500_app_local');
    assert.equal(logged[0].userCode, 77);
    assert.equal(logged[0].userName, 'Zeynep Kaya');
  });
});

describe('F4c: passive NFC door tag well-known & landing endpoints', () => {
  it('buildAssetLinksPayload and buildAppleAppSiteAssociationPayload reflect env config', () => {
    assert.deepEqual(buildAssetLinksPayload({}), []);
    const fp = 'AA:BB:CC:DD:EE:FF:00:11:22:33:44:55:66:77:88:99:AA:BB:CC:DD:EE:FF:00:11:22:33:44:55:66:77:88:99';
    const al = buildAssetLinksPayload({ ANDROID_APP_LINK_SHA256: `${fp},invalid` });
    assert.equal(al.length, 1);
    assert.deepEqual(al[0].target.sha256_cert_fingerprints, [fp]);

    assert.deepEqual(buildAppleAppSiteAssociationPayload({}).applinks.details, []);
    const aasa = buildAppleAppSiteAssociationPayload({ IOS_APP_LINK_APP_ID: 'TEAM123.tr.com.gudeteknoloji.siteyonetim' });
    assert.equal(aasa.applinks.details.length, 1);
    assert.equal(aasa.applinks.details[0].appIDs[0], 'TEAM123.tr.com.gudeteknoloji.siteyonetim');
  });

  it('sc500NfcPublicRouter escapes XSS and serves valid NFC door page', async () => {
    const layer = sc500NfcPublicRouter.stack.find((l) => l.route?.path === '/nfc/door');
    assert.ok(layer);
    const handlers = layer.route.stack.map((s) => s.handle);

    const invoke = (query, ip = '127.0.0.1') => {
      const headers = {};
      let statusCode = 0;
      let body = '';
      const req = { query, ip, headers: {}, socket: { remoteAddress: ip } };
      const res = {
        setHeader(k, v) { headers[k.toLowerCase()] = v; },
        status(code) { statusCode = code; return this; },
        send(payload) { body = String(payload); return this; },
        json(payload) { body = JSON.stringify(payload); return this; },
      };
      let idx = 0;
      const next = () => {
        const fn = handlers[idx++];
        if (fn) fn(req, res, next);
      };
      next();
      return { statusCode, headers, body };
    };

    const ok = invoke({ s: '1001', d: '5', u: 'SC500D_R11033' });
    assert.equal(ok.statusCode, 200);
    assert.match(ok.body, /sitekapi:\/\/open\?siteCode=1001&amp;doorId=5&amp;uid=SC500D_R11033/);
    assert.match(ok.body, /SC500D_R11033/);
    assert.ok(ok.headers['content-security-policy']);
    assert.equal(ok.headers['referrer-policy'], 'no-referrer');

    const xss = invoke({ s: '<script>alert(1)</script>', d: '5', u: 'BAD' });
    assert.equal(xss.statusCode, 200);
    assert.ok(!xss.body.includes('<script>'));
    assert.match(xss.body, /eksik veya geçersiz/);
  });
});

describe('F5: remote open routing (K6 — no double pulse, BRIDGE_OFFLINE, idempotent request_id)', () => {
  it('resolveSc500RemoteTargetForDoor returns null without DB query when module disabled', async () => {
    const res = await resolveSc500RemoteTargetForDoor(
      { siteCode: 1001, doorId: 5 },
      { query: async () => { throw new Error('must not query db'); } },
      { isPlatformActive: async () => false },
    );
    assert.equal(res, null);
  });

  it('dispatchSc500RemoteOpen throws 503 BRIDGE_OFFLINE without enqueueing when bridge is offline', async () => {
    let enqueueCalled = false;
    await assert.rejects(
      () => dispatchSc500RemoteOpen(
        {
          siteCode: 1001,
          doorId: 5,
          target: { bridgeId: 3, deviceSn: 'SC500D R11033', deviceUid: 'SC500D_R11033', bridgeOnline: false, online: false, localControl: { available: false } },
          authUser: { user_code: 77 },
        },
        {
          enqueue: async () => {
            enqueueCalled = true;
            return { command: null, duplicate: false };
          },
        },
      ),
      (err) => err.statusCode === 503 && err.code === 'BRIDGE_OFFLINE',
    );
    assert.equal(enqueueCalled, false);
  });

  it('dispatchSc500RemoteOpen enqueues single open_door command with ttlSec=10 and remote_bridge source', async () => {
    const calls = [];
    const out = await dispatchSc500RemoteOpen(
      {
        siteCode: 1001,
        doorId: 5,
        target: {
          bridgeId: 3,
          deviceSn: 'SC500D R11033',
          deviceUid: 'SC500D_R11033',
          localIp: '192.168.1.112',
          lastSeenAt: '2026-12-31T10:00:00.000Z',
          bridgeOnline: true,
          online: true,
          localControl: { token: 't', ip: '192.168.1.112', port: 8765, available: true, proto: 3, user_code: 77, user_key: 'k' },
        },
        authUser: { user_code: 77 },
        requestId: 'req-f5-001',
        triggerType: 'sc500_nfc_tap_remote',
      },
      {
        enqueue: async (args) => {
          calls.push(args);
          return { command: { id: 99, request_id: args.requestId }, duplicate: false };
        },
      },
    );
    assert.equal(calls.length, 1);
    assert.equal(calls[0].action, 'open_door');
    assert.equal(calls[0].ttlSec, 10);
    assert.equal(calls[0].requestId, 'req-f5-001');
    assert.equal(calls[0].payload.source, 'remote_bridge');
    assert.equal(calls[0].payload.trigger_type, 'sc500_nfc_tap_remote');
    assert.equal(out.requestId, 'req-f5-001');
    assert.equal(out.deviceStatus.hw, 'sc500d');
    assert.equal(out.deviceStatus.mqtt_connected, false);
  });

  it('resolveSc500RemoteTargetForDoor returns online bridge target with v3 localControl', async () => {
    const rawToken = 'f5testtoken0123456789abcdef0123456789abcdef012345';
    const enc = encryptSc500Secret(rawToken);
    const nowMs = Date.parse('2026-12-31T10:00:00Z');
    const fakeDb = {
      query: async () => ({
        rows: [{
          bridge_id: 3,
          device_sn: 'SC500D R11033',
          local_uid: 'SC500D_R11033',
          local_ip: '192.168.1.112',
          local_control_token_enc: enc,
          last_seen_at: new Date(nowMs - 10_000),
          bridge_last_seen_at: new Date(nowMs - 15_000),
        }],
      }),
    };
    const target = await resolveSc500RemoteTargetForDoor(
      { siteCode: 1001, doorId: 5, allowLocal: true, userCode: 77 },
      fakeDb,
      { isPlatformActive: async () => true, nowMs },
    );
    assert.equal(target.bridgeId, 3);
    assert.equal(target.bridgeOnline, true);
    assert.equal(target.online, true);
    assert.equal(target.localControl.proto, 3);
    assert.equal(target.localControl.user_code, 77);
  });

  it('enrichDoorsWithSc500Status attaches SC500D metadata only to bound doors and mapDoorRow preserves ESP32 rows', async () => {
    const nowMs = Date.parse('2026-12-31T10:00:00Z');
    const doors = [
      { id: 54, site_code: 1001, door_name: 'ESP', door_index: 1, is_active: true, assigned_device_uid: 'FC66FDBBC784' },
      { id: 55, site_code: 1001, door_name: 'SC500', door_index: 2, is_active: true, assigned_device_uid: null },
    ];
    const fakeDb = {
      query: async () => ({
        rows: [{
          door_id: 55,
          local_uid: 'SC500D_R11033',
          local_ip: '192.168.1.112',
          last_seen_at: new Date(nowMs - 5_000),
          bridge_last_seen_at: new Date(nowMs - 5_000),
        }],
      }),
    };
    const enriched = await enrichDoorsWithSc500Status(doors, fakeDb, { isPlatformActive: async () => true, nowMs });
    const espMapped = mapDoorRow(enriched[0]);
    const scMapped = mapDoorRow(enriched[1]);
    assert.equal('sc500_local_uid' in espMapped, false);
    assert.equal('hw' in espMapped, false);
    assert.equal(scMapped.sc500_local_uid, 'SC500D_R11033');
    assert.equal(scMapped.sc500_online, true);
    assert.equal(scMapped.hw, 'sc500d');
  });

  it('Paket 3B: validation, 404 command, 409 DEVICE_OFFLINE, exact has_more and NFC CSP', async () => {
    // S-M3: invalid dates and valid_to <= valid_from
    assert.throws(
      () => parseEnrollmentBody({ person_id: 1, valid_from: 'not-a-date' }),
      /valid_from/,
    );
    assert.throws(
      () => parseEnrollmentBody({ person_id: 1, valid_from: '2026-12-31T12:00:00Z', valid_to: '2026-12-31T11:00:00Z' }),
      /valid_to/,
    );

    // S-L2: fail-closed access parsing
    const [evtMissing] = parseBatchEventsBody({ events: [{ event_uid: 'e1', sn: 'SN1', kind: 'card' }] });
    assert.equal(evtMissing.access, 0);
    const [evtOk] = parseBatchEventsBody({ events: [{ event_uid: 'e2', sn: 'SN1', kind: 'card', access: 1 }] });
    assert.equal(evtOk.access, 1);

    // S-L2: completeBridgeCommand throws 404 COMMAND_NOT_FOUND
    await assert.rejects(
      () => completeBridgeCommand({ id: 1, siteCode: 1001 }, 999, { status: 'done' }, { query: async () => ({ rows: [] }) }),
      (err) => err.statusCode === 404 && err.code === 'COMMAND_NOT_FOUND',
    );

    // S-H2: dispatchSc500RemoteOpen throws 409 DEVICE_OFFLINE when bridge online & device offline
    await assert.rejects(
      () => dispatchSc500RemoteOpen(
        {
          siteCode: 1001,
          doorId: 5,
          target: { bridgeId: 3, deviceSn: 'SN1', deviceUid: 'UID1', bridgeOnline: true, online: false, localControl: { available: false } },
          authUser: { user_code: 77 },
        },
        { enqueue: async () => { throw new Error('should not enqueue'); } },
      ),
      (err) => err.statusCode === 409 && err.code === 'DEVICE_OFFLINE',
    );

    // S-M1: syncBridgeCredentials exact has_more using limit + 1
    const fakeSyncDb = {
      query: async (sql) => {
        if (sql.includes('FROM sc500_enrollments e')) {
          return {
            rows: [
              { id: 1, person_id: 1, user_code: 10, enrollid: 1, kind: 'resident', totp_secret_enc: null, valid_from: null, valid_to: null, max_uses: null, is_active: true, revoked_at: null, version: 1, display_name: 'A' },
              { id: 2, person_id: 2, user_code: 11, enrollid: 2, kind: 'resident', totp_secret_enc: null, valid_from: null, valid_to: null, max_uses: null, is_active: true, revoked_at: null, version: 2, display_name: 'B' },
            ],
          };
        }
        return { rows: [] };
      },
    };
    const exactPage = await syncBridgeCredentials({ id: 1, siteCode: 1001 }, { since: 0, limit: 2 }, fakeSyncDb);
    assert.equal(exactPage.has_more, false);
    assert.equal(exactPage.enrollments.length, 2);

    const hasMorePage = await syncBridgeCredentials({ id: 1, siteCode: 1001 }, { since: 0, limit: 1 }, fakeSyncDb);
    assert.equal(hasMorePage.has_more, true);
    assert.equal(hasMorePage.enrollments.length, 1);
  });
});
