// SC500D Geçiş Terminali (F1) şeması: 139. migrations/139_sc500_access.sql ile AYNI ifadeler, AYNI sırayla (test: sc500_access_schema).
//
// 5 yeni tablo (ekleyici; mevcut tablolara ALTER / DROP YOK):
//   sc500_bridges, sc500_bridge_devices, sc500_enrollments, sc500_bridge_events, sc500_bridge_commands.
// Açılış deadlock'u dersi (card_access_schema.js ile aynı desen): tablolar FK'sız oluşturulur; her FK ayrı katalog korumalı
// DO $$ ... pg_constraint ... END $$ ifadesidir; her şey varsa hiçbir ifade gönderilmez (kilit alınmaz).
// Bu dosya db.js'i İÇE AKTARMAZ (döngü olmasın).

function foreignKeySql(table, column, parent, parentColumn, onDelete) {
  const name = `${table}_${column}_fkey`;
  return `
    DO $$
    BEGIN
      IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = '${name}' AND conrelid = '${table}'::regclass
      ) THEN
        ALTER TABLE ${table} ADD CONSTRAINT ${name} FOREIGN KEY (${column}) REFERENCES ${parent}(${parentColumn}) ON DELETE ${onDelete};
      END IF;
    END $$
  `;
}

export const SC500_ACCESS_DDL = Object.freeze({
  bridgesTable: `
    CREATE TABLE IF NOT EXISTS sc500_bridges (
      id BIGSERIAL PRIMARY KEY,
      site_code BIGINT NOT NULL,
      bridge_uid TEXT NOT NULL,
      name TEXT NOT NULL,
      key_hash TEXT NOT NULL,
      key_last4 TEXT NOT NULL,
      is_active BOOLEAN NOT NULL DEFAULT TRUE,
      revoked_at TIMESTAMPTZ,
      claimed_at TIMESTAMPTZ,
      last_seen_at TIMESTAMPTZ,
      app_version TEXT,
      last_status JSONB,
      created_by INTEGER,
      created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
      updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
      CONSTRAINT chk_sc500_bridges_uid CHECK (bridge_uid ~ '^[A-Za-z0-9_-]{3,64}$'),
      CONSTRAINT chk_sc500_bridges_name CHECK (char_length(name) BETWEEN 1 AND 80),
      CONSTRAINT chk_sc500_bridges_revoked CHECK (is_active = (revoked_at IS NULL))
    )
  `,
  bridgesSiteFk: foreignKeySql('sc500_bridges', 'site_code', 'sites', 'site_code', 'CASCADE'),
  bridgesCreatedByFk: foreignKeySql('sc500_bridges', 'created_by', 'users', 'user_code', 'SET NULL'),
  bridgesSiteUidActiveIndex: `CREATE UNIQUE INDEX IF NOT EXISTS uq_sc500_bridges_site_uid_active ON sc500_bridges (site_code, bridge_uid) WHERE is_active`,

  devicesTable: `
    CREATE TABLE IF NOT EXISTS sc500_bridge_devices (
      id BIGSERIAL PRIMARY KEY,
      site_code BIGINT NOT NULL,
      bridge_id BIGINT NOT NULL,
      device_sn TEXT NOT NULL,
      door_id BIGINT,
      local_uid TEXT NOT NULL,
      local_control_token_enc TEXT,
      local_ip TEXT,
      is_active BOOLEAN NOT NULL DEFAULT TRUE,
      last_seen_at TIMESTAMPTZ,
      created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
      updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
      CONSTRAINT chk_sc500_devices_local_uid CHECK (local_uid ~ '^[0-9A-Z_-]{4,32}$')
    )
  `,
  devicesSiteFk: foreignKeySql('sc500_bridge_devices', 'site_code', 'sites', 'site_code', 'CASCADE'),
  devicesBridgeFk: foreignKeySql('sc500_bridge_devices', 'bridge_id', 'sc500_bridges', 'id', 'CASCADE'),
  devicesDoorFk: foreignKeySql('sc500_bridge_devices', 'door_id', 'site_doors', 'id', 'SET NULL'),
  devicesBridgeSnIndex: `CREATE UNIQUE INDEX IF NOT EXISTS uq_sc500_devices_bridge_sn ON sc500_bridge_devices (bridge_id, device_sn)`,
  devicesSiteLocalUidActiveIndex: `CREATE UNIQUE INDEX IF NOT EXISTS uq_sc500_devices_site_local_uid_active ON sc500_bridge_devices (site_code, local_uid) WHERE is_active`,

  enrollmentsTable: `
    CREATE TABLE IF NOT EXISTS sc500_enrollments (
      id BIGSERIAL PRIMARY KEY,
      site_code BIGINT NOT NULL,
      person_id BIGINT,
      user_code INTEGER,
      enrollid INTEGER NOT NULL,
      kind TEXT NOT NULL DEFAULT 'resident',
      display_name TEXT,
      totp_secret_enc TEXT,
      valid_from TIMESTAMPTZ NOT NULL DEFAULT NOW(),
      valid_to TIMESTAMPTZ,
      max_uses INTEGER,
      is_active BOOLEAN NOT NULL DEFAULT TRUE,
      revoked_at TIMESTAMPTZ,
      version BIGSERIAL NOT NULL,
      created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
      updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
      CONSTRAINT chk_sc500_enrollments_enrollid CHECK (enrollid > 0),
      CONSTRAINT chk_sc500_enrollments_kind CHECK (kind IN ('resident', 'guest')),
      CONSTRAINT chk_sc500_enrollments_revoked CHECK (is_active = (revoked_at IS NULL))
    )
  `,
  enrollmentsSiteFk: foreignKeySql('sc500_enrollments', 'site_code', 'sites', 'site_code', 'CASCADE'),
  enrollmentsPersonFk: foreignKeySql('sc500_enrollments', 'person_id', 'site_people', 'id', 'CASCADE'),
  enrollmentsUserFk: foreignKeySql('sc500_enrollments', 'user_code', 'users', 'user_code', 'SET NULL'),
  enrollmentsSiteEnrollidIndex: `CREATE UNIQUE INDEX IF NOT EXISTS uq_sc500_enrollments_site_enrollid ON sc500_enrollments (site_code, enrollid)`,
  enrollmentsSitePersonActiveIndex: `CREATE UNIQUE INDEX IF NOT EXISTS uq_sc500_enrollments_site_person_active ON sc500_enrollments (site_code, person_id) WHERE person_id IS NOT NULL AND is_active`,
  enrollmentsSiteVersionIndex: `CREATE INDEX IF NOT EXISTS idx_sc500_enrollments_site_version ON sc500_enrollments (site_code, version)`,

  eventsTable: `
    CREATE TABLE IF NOT EXISTS sc500_bridge_events (
      id BIGSERIAL PRIMARY KEY,
      site_code BIGINT NOT NULL,
      bridge_id BIGINT NOT NULL,
      event_uid TEXT NOT NULL,
      device_sn TEXT NOT NULL,
      door_id BIGINT,
      kind TEXT NOT NULL,
      event_time TIMESTAMPTZ,
      pc_received_at TIMESTAMPTZ,
      enrollid INTEGER,
      user_code INTEGER,
      access SMALLINT NOT NULL DEFAULT 1,
      source TEXT,
      detail JSONB,
      received_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
      CONSTRAINT chk_sc500_events_access CHECK (access IN (0, 1))
    )
  `,
  eventsSiteFk: foreignKeySql('sc500_bridge_events', 'site_code', 'sites', 'site_code', 'CASCADE'),
  eventsBridgeFk: foreignKeySql('sc500_bridge_events', 'bridge_id', 'sc500_bridges', 'id', 'CASCADE'),
  eventsDoorFk: foreignKeySql('sc500_bridge_events', 'door_id', 'site_doors', 'id', 'SET NULL'),
  eventsBridgeUidIndex: `CREATE UNIQUE INDEX IF NOT EXISTS uq_sc500_events_bridge_uid ON sc500_bridge_events (bridge_id, event_uid)`,
  eventsSiteReceivedIndex: `CREATE INDEX IF NOT EXISTS idx_sc500_events_site_received ON sc500_bridge_events (site_code, received_at DESC)`,

  commandsTable: `
    CREATE TABLE IF NOT EXISTS sc500_bridge_commands (
      id BIGSERIAL PRIMARY KEY,
      site_code BIGINT NOT NULL,
      bridge_id BIGINT NOT NULL,
      request_id TEXT NOT NULL,
      action TEXT NOT NULL,
      device_sn TEXT,
      payload JSONB NOT NULL DEFAULT '{}'::jsonb,
      status TEXT NOT NULL DEFAULT 'pending',
      expires_at TIMESTAMPTZ NOT NULL,
      picked_at TIMESTAMPTZ,
      completed_at TIMESTAMPTZ,
      result JSONB,
      requested_by INTEGER,
      created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
      CONSTRAINT chk_sc500_commands_action CHECK (action IN ('open_door', 'sync_now', 'ping')),
      CONSTRAINT chk_sc500_commands_status CHECK (status IN ('pending', 'running', 'done', 'failed', 'expired'))
    )
  `,
  commandsSiteFk: foreignKeySql('sc500_bridge_commands', 'site_code', 'sites', 'site_code', 'CASCADE'),
  commandsBridgeFk: foreignKeySql('sc500_bridge_commands', 'bridge_id', 'sc500_bridges', 'id', 'CASCADE'),
  commandsRequestedByFk: foreignKeySql('sc500_bridge_commands', 'requested_by', 'users', 'user_code', 'SET NULL'),
  commandsBridgeRequestIndex: `CREATE UNIQUE INDEX IF NOT EXISTS uq_sc500_commands_bridge_request ON sc500_bridge_commands (bridge_id, request_id)`,
  commandsPendingIndex: `CREATE INDEX IF NOT EXISTS idx_sc500_commands_pending ON sc500_bridge_commands (bridge_id, status, id)`,
});

const STEPS = Object.freeze([
  ['bridgesTable', { table: 'sc500_bridges' }],
  ['bridgesSiteFk', { fk: 'sc500_bridges_site_code_fkey', on: 'sc500_bridges', parent: 'sites' }],
  ['bridgesCreatedByFk', { fk: 'sc500_bridges_created_by_fkey', on: 'sc500_bridges', parent: 'users' }],
  ['bridgesSiteUidActiveIndex', { index: 'uq_sc500_bridges_site_uid_active', on: 'sc500_bridges' }],

  ['devicesTable', { table: 'sc500_bridge_devices' }],
  ['devicesSiteFk', { fk: 'sc500_bridge_devices_site_code_fkey', on: 'sc500_bridge_devices', parent: 'sites' }],
  ['devicesBridgeFk', { fk: 'sc500_bridge_devices_bridge_id_fkey', on: 'sc500_bridge_devices', parent: 'sc500_bridges' }],
  ['devicesDoorFk', { fk: 'sc500_bridge_devices_door_id_fkey', on: 'sc500_bridge_devices', parent: 'site_doors' }],
  ['devicesBridgeSnIndex', { index: 'uq_sc500_devices_bridge_sn', on: 'sc500_bridge_devices' }],
  ['devicesSiteLocalUidActiveIndex', { index: 'uq_sc500_devices_site_local_uid_active', on: 'sc500_bridge_devices' }],

  ['enrollmentsTable', { table: 'sc500_enrollments' }],
  ['enrollmentsSiteFk', { fk: 'sc500_enrollments_site_code_fkey', on: 'sc500_enrollments', parent: 'sites' }],
  ['enrollmentsPersonFk', { fk: 'sc500_enrollments_person_id_fkey', on: 'sc500_enrollments', parent: 'site_people' }],
  ['enrollmentsUserFk', { fk: 'sc500_enrollments_user_code_fkey', on: 'sc500_enrollments', parent: 'users' }],
  ['enrollmentsSiteEnrollidIndex', { index: 'uq_sc500_enrollments_site_enrollid', on: 'sc500_enrollments' }],
  ['enrollmentsSitePersonActiveIndex', { index: 'uq_sc500_enrollments_site_person_active', on: 'sc500_enrollments' }],
  ['enrollmentsSiteVersionIndex', { index: 'idx_sc500_enrollments_site_version', on: 'sc500_enrollments' }],

  ['eventsTable', { table: 'sc500_bridge_events' }],
  ['eventsSiteFk', { fk: 'sc500_bridge_events_site_code_fkey', on: 'sc500_bridge_events', parent: 'sites' }],
  ['eventsBridgeFk', { fk: 'sc500_bridge_events_bridge_id_fkey', on: 'sc500_bridge_events', parent: 'sc500_bridges' }],
  ['eventsDoorFk', { fk: 'sc500_bridge_events_door_id_fkey', on: 'sc500_bridge_events', parent: 'site_doors' }],
  ['eventsBridgeUidIndex', { index: 'uq_sc500_events_bridge_uid', on: 'sc500_bridge_events' }],
  ['eventsSiteReceivedIndex', { index: 'idx_sc500_events_site_received', on: 'sc500_bridge_events' }],

  ['commandsTable', { table: 'sc500_bridge_commands' }],
  ['commandsSiteFk', { fk: 'sc500_bridge_commands_site_code_fkey', on: 'sc500_bridge_commands', parent: 'sites' }],
  ['commandsBridgeFk', { fk: 'sc500_bridge_commands_bridge_id_fkey', on: 'sc500_bridge_commands', parent: 'sc500_bridges' }],
  ['commandsRequestedByFk', { fk: 'sc500_bridge_commands_requested_by_fkey', on: 'sc500_bridge_commands', parent: 'users' }],
  ['commandsBridgeRequestIndex', { index: 'uq_sc500_commands_bridge_request', on: 'sc500_bridge_commands' }],
  ['commandsPendingIndex', { index: 'idx_sc500_commands_pending', on: 'sc500_bridge_commands' }],
]);

export const SC500_ACCESS_DDL_ORDER = Object.freeze(STEPS.map(([name]) => name));

const RETRYABLE = new Set(['40P01', '55P03']);
export const schemaTuning = { retryDelayMs: 300 };

async function runDdl(client, sql) {
  for (let attempt = 1; ; attempt += 1) {
    try {
      await client.query(sql);
      return;
    } catch (error) {
      if (!RETRYABLE.has(error?.code) || attempt >= 6) throw error;
      await new Promise((resolve) => setTimeout(resolve, schemaTuning.retryDelayMs * attempt));
    }
  }
}

export async function ensureSc500AccessSchema(client) {
  const tables = [
    'sc500_bridges',
    'sc500_bridge_devices',
    'sc500_enrollments',
    'sc500_bridge_events',
    'sc500_bridge_commands',
    'site_doors',
    'site_people',
  ];
  const indexes = STEPS.filter(([, spec]) => spec.index).map(([, spec]) => spec.index);
  const foreignKeys = STEPS.filter(([, spec]) => spec.fk).map(([, spec]) => spec.fk);
  const found = await client.query(
    `
      SELECT
        ARRAY(SELECT t FROM unnest($1::TEXT[]) AS t WHERE to_regclass('public.' || t) IS NOT NULL) AS tables,
        ARRAY(SELECT indexname::TEXT FROM pg_indexes WHERE schemaname = 'public' AND indexname = ANY($2::TEXT[])) AS indexes,
        ARRAY(
          SELECT (SELECT r.relname::TEXT FROM pg_class r WHERE r.oid = c.conrelid) || '.' || c.conname::TEXT
          FROM pg_constraint c
          WHERE c.contype = 'f' AND c.connamespace = 'public'::regnamespace AND c.conname = ANY($3::TEXT[])
        ) AS fks
    `,
    [tables, indexes, foreignKeys],
  );
  const presentTables = new Set(found.rows[0]?.tables ?? []);
  const presentIndexes = new Set(found.rows[0]?.indexes ?? []);
  const presentFks = new Set(found.rows[0]?.fks ?? []);
  const hasParent = (parent) => parent === 'sites' || parent === 'users' || presentTables.has(parent);
  const fkPresent = (spec) => presentFks.has(`${spec.on}.${spec.fk}`);
  const pending = STEPS.filter(([, spec]) => {
    if (spec.table) return !presentTables.has(spec.table);
    if (spec.fk) return presentTables.has(spec.on) && hasParent(spec.parent) && !fkPresent(spec);
    return !presentIndexes.has(spec.index);
  });
  if (pending.length === 0) {
    return;
  }
  await client.query("SET lock_timeout = '2s'");
  try {
    for (const [name, spec] of STEPS) {
      if (spec.table) {
        if (presentTables.has(spec.table)) continue;
        await runDdl(client, SC500_ACCESS_DDL[name]);
        presentTables.add(spec.table);
      } else if (spec.fk) {
        if (!presentTables.has(spec.on) || !hasParent(spec.parent) || fkPresent(spec)) continue;
        await runDdl(client, SC500_ACCESS_DDL[name]);
        presentFks.add(`${spec.on}.${spec.fk}`);
      } else if (!presentIndexes.has(spec.index) && presentTables.has(spec.on)) {
        await runDdl(client, SC500_ACCESS_DDL[name]);
      }
    }
  } finally {
    await client.query('RESET lock_timeout').catch(() => {});
  }
}
