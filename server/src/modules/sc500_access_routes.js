// SC500D Geçiş Terminali (F1) rotaları.
//
// Köprü uçları (/bridge/v1/* — kimlik: Authorization: Bearer <id>.<48-hex> veya X-Bridge-Key; Cache-Control: no-store):
//   POST /bridge/v1/claim
//   POST /bridge/v1/heartbeat
//   POST /bridge/v1/events/batch
//   GET  /bridge/v1/credentials/sync?since=&limit=
//   GET  /bridge/v1/commands/wait?timeout=25
//   POST /bridge/v1/commands/:id/result
//
// Yönetici uçları (/manager/sites/:siteCode/sc500/* — authRequired; kurul salt-okur; modül kapalıysa 403 MODULE_DISABLED):
//   GET  /manager/sites/:siteCode/sc500/bridges
//   POST /manager/sites/:siteCode/sc500/bridges
//   POST /manager/sites/:siteCode/sc500/bridges/:id/revoke
//   PUT  /manager/sites/:siteCode/sc500/bridges/:id/devices
//   POST /manager/sites/:siteCode/sc500/enrollments

import express from 'express';
import { authRequired } from '../middlewares/auth_middleware.js';
import { createRuleLimiter } from '../middlewares/rate_limiters.js';
import { HOUR_MS, ipKey, respondError, userKey } from './route_helpers.js';
import { resolveSc500ManagerAccess } from './sc500_access_access.js';
import {
  DEFAULT_COMMAND_WAIT_SEC,
  MAX_BRIDGE_BODY_BYTES,
  MAX_MANAGER_BODY_BYTES,
  SC500_SCHEMA_VERSION,
  bodyTooLarge,
  bridgeKeyFromHeaders,
} from './sc500_access_common.js';
import { completeBridgeCommand, waitForBridgeCommands } from './sc500_access_commands.js';
import {
  authenticateBridge,
  claimBridge,
  createBridge,
  createOrEnsureEnrollment,
  getMySc500Credentials,
  heartbeatBridge,
  ingestEventsBatch,
  listBridges,
  listEnrollments,
  revokeBridge,
  revokeEnrollment,
  syncBridgeCredentials,
  upsertBridgeDevice,
} from './sc500_access_service.js';

export const sc500AccessRouter = express.Router();

const bridgeLimiter = createRuleLimiter({
  rules: [{ windowMs: HOUR_MS, max: 30000, key: ipKey }],
  message: 'Çok fazla köprü isteği.',
  includeRetryBody: true,
});

const managerReadLimiter = createRuleLimiter({
  rules: [
    { windowMs: HOUR_MS, max: 1200, key: userKey },
    { windowMs: HOUR_MS, max: 12000, key: ipKey },
  ],
  message: 'Çok fazla istek. Biraz sonra tekrar deneyin.',
  includeRetryBody: true,
});

const managerWriteLimiter = createRuleLimiter({
  rules: [
    { windowMs: HOUR_MS, max: 120, key: userKey },
    { windowMs: HOUR_MS, max: 1200, key: ipKey },
  ],
  message: 'Çok fazla SC500D işlemi. Biraz sonra tekrar deneyin.',
  includeRetryBody: true,
});

const bodyOf = (req) => (req.body && typeof req.body === 'object' && !Array.isArray(req.body) ? req.body : {});

function assertBodySize(req, limitBytes) {
  if (req.method === 'GET') return;
  const declared = Number(req.headers['content-length']);
  const size = Number.isFinite(declared) && declared > 0 ? declared : Buffer.byteLength(JSON.stringify(req.body ?? {}));
  if (size > limitBytes) throw bodyTooLarge();
}

function bridgeHandler({ context, fallback, allowDisabledModule = false }, run) {
  return [
    bridgeLimiter,
    async (req, res) => {
      try {
        assertBodySize(req, MAX_BRIDGE_BODY_BYTES);
        const bridge = await authenticateBridge(bridgeKeyFromHeaders(req.headers), undefined, { allowDisabledModule });
        res.set('Cache-Control', 'no-store');
        const payload = await run({ req, res, bridge });
        if (!res.headersSent) {
          return res.json(payload);
        }
        return undefined;
      } catch (error) {
        if (res.headersSent) return undefined;
        return respondError(res, context, error, fallback);
      }
    },
  ];
}

function managerHandler({ context, fallback, write = false }, run) {
  return async (req, res) => {
    try {
      assertBodySize(req, MAX_MANAGER_BODY_BYTES);
      const access = await resolveSc500ManagerAccess(req, res, { write });
      if (!access) return undefined;
      const { status = 200, body } = await run({ req, access });
      return res.status(status).json(body);
    } catch (error) {
      return respondError(res, context, error, fallback);
    }
  };
}

const BRIDGE_BASE = '/bridge/v1';

sc500AccessRouter.post(
  `${BRIDGE_BASE}/claim`,
  ...bridgeHandler({ context: 'sc500_bridge_claim', fallback: 'Köprü kaydı doğrulanamadı.' }, ({ req, bridge }) =>
    claimBridge(bridge, bodyOf(req))),
);

sc500AccessRouter.post(
  `${BRIDGE_BASE}/heartbeat`,
  ...bridgeHandler({ context: 'sc500_bridge_heartbeat', fallback: 'Kalp atışı kaydedilemedi.' }, ({ req, bridge }) =>
    heartbeatBridge(bridge, bodyOf(req))),
);

sc500AccessRouter.post(
  `${BRIDGE_BASE}/events/batch`,
  ...bridgeHandler({ context: 'sc500_bridge_events', fallback: 'Olaylar kaydedilemedi.' }, ({ req, bridge }) =>
    ingestEventsBatch(bridge, bodyOf(req))),
);

sc500AccessRouter.get(
  `${BRIDGE_BASE}/credentials/sync`,
  ...bridgeHandler({ context: 'sc500_bridge_sync', fallback: 'Yetki listesi alınamadı.', allowDisabledModule: true }, ({ req, bridge }) =>
    syncBridgeCredentials(bridge, req.query)),
);

sc500AccessRouter.get(
  `${BRIDGE_BASE}/commands/wait`,
  ...bridgeHandler({ context: 'sc500_bridge_commands_wait', fallback: 'Komutlar beklenemedi.' }, async ({ req, res, bridge }) => {
    const abortController = new AbortController();
    const onClose = () => {
      if (!res.writableEnded) abortController.abort();
    };
    res.on('close', onClose);
    try {
      const timeoutSec = req.query.timeout !== undefined ? Number(req.query.timeout) : DEFAULT_COMMAND_WAIT_SEC;
      const commands = await waitForBridgeCommands(bridge.id, {
        timeoutSec,
        signal: abortController.signal,
      });
      return {
        ok: true,
        schema_version: SC500_SCHEMA_VERSION,
        server_time: new Date().toISOString(),
        commands,
      };
    } finally {
      res.removeListener('close', onClose);
    }
  }),
);

sc500AccessRouter.post(
  `${BRIDGE_BASE}/commands/:id/result`,
  ...bridgeHandler({ context: 'sc500_bridge_command_result', fallback: 'Komut sonucu kaydedilemedi.' }, ({ req, bridge }) =>
    completeBridgeCommand(bridge, req.params.id, bodyOf(req))),
);

const MGR_BASE = '/manager/sites/:siteCode/sc500';

sc500AccessRouter.get(
  `${MGR_BASE}/bridges`,
  authRequired,
  managerReadLimiter,
  managerHandler({ context: 'sc500_list_bridges', fallback: 'Köprüler yüklenemedi.' }, async ({ access }) => ({
    body: await listBridges(access.siteCode),
  })),
);

sc500AccessRouter.post(
  `${MGR_BASE}/bridges`,
  authRequired,
  managerWriteLimiter,
  managerHandler({ context: 'sc500_create_bridge', fallback: 'Köprü oluşturulamadı.', write: true }, async ({ req, access }) => ({
    status: 201,
    body: await createBridge({ siteCode: access.siteCode, actor: req.authUser, body: bodyOf(req) }),
  })),
);

sc500AccessRouter.post(
  `${MGR_BASE}/bridges/:id/revoke`,
  authRequired,
  managerWriteLimiter,
  managerHandler({ context: 'sc500_revoke_bridge', fallback: 'Köprü iptal edilemedi.', write: true }, async ({ req, access }) => ({
    body: await revokeBridge({ siteCode: access.siteCode, actor: req.authUser, rawId: req.params.id }),
  })),
);

sc500AccessRouter.put(
  `${MGR_BASE}/bridges/:id/devices`,
  authRequired,
  managerWriteLimiter,
  managerHandler({ context: 'sc500_upsert_device', fallback: 'Cihaz eşlemesi kaydedilemedi.', write: true }, async ({ req, access }) => ({
    body: await upsertBridgeDevice({ siteCode: access.siteCode, actor: req.authUser, rawBridgeId: req.params.id, body: bodyOf(req) }),
  })),
);

sc500AccessRouter.post(
  `${MGR_BASE}/enrollments`,
  authRequired,
  managerWriteLimiter,
  managerHandler({ context: 'sc500_create_enrollment', fallback: 'Kayıt oluşturulamadı.', write: true }, async ({ req, access }) => {
    const result = await createOrEnsureEnrollment({ siteCode: access.siteCode, actor: req.authUser, body: bodyOf(req) });
    return { status: result.created ? 201 : 200, body: result };
  }),
);

sc500AccessRouter.get(
  `${MGR_BASE}/enrollments`,
  authRequired,
  managerReadLimiter,
  managerHandler({ context: 'sc500_list_enrollments', fallback: 'Kayıtlar yüklenemedi.' }, async ({ req, access }) => ({
    body: await listEnrollments(access.siteCode, req.query),
  })),
);

sc500AccessRouter.post(
  `${MGR_BASE}/enrollments/:id/revoke`,
  authRequired,
  managerWriteLimiter,
  managerHandler({ context: 'sc500_revoke_enrollment', fallback: 'Kayıt iptal edilemedi.', write: true }, async ({ req, access }) => ({
    body: await revokeEnrollment({ siteCode: access.siteCode, actor: req.authUser, rawId: req.params.id }),
  })),
);

// Sakin: kişiye özel SC500D TOTP QR anahtarları (yalnız yetkili SC500D kapıları; Cache-Control: no-store)
sc500AccessRouter.get(
  '/app/sc500/credentials',
  authRequired,
  managerReadLimiter,
  async (req, res) => {
    try {
      res.set('Cache-Control', 'no-store');
      const body = await getMySc500Credentials(req.authUser, req.query);
      return res.json(body);
    } catch (error) {
      return respondError(res, 'sc500_my_credentials', error, 'SC500D QR anahtarları alınamadı.');
    }
  },
);
