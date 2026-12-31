// SC500D Geçiş Terminali (139) şema testleri (DB'siz):
// migration 139 <-> sc500_access_schema.js birebir aynı DDL (aynı sıra), ekleyici / idempotent,
// ve ensureSc500AccessSchema katalog kontrolü (her şey varsa sıfır DDL / sıfır kilit).
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { DEFAULT_MIGRATIONS_DIR, findUnsafeStatements, listMigrations } from '../scripts/migrate.js';
import {
  SC500_ACCESS_DDL,
  SC500_ACCESS_DDL_ORDER,
  ensureSc500AccessSchema,
  schemaTuning,
} from '../src/modules/sc500_access_schema.js';

schemaTuning.retryDelayMs = 1;

const here = path.dirname(fileURLToPath(import.meta.url));
const MIGRATION = readFileSync(path.join(DEFAULT_MIGRATIONS_DIR, '139_sc500_access.sql'), 'utf8').replace(/\r\n/g, '\n');
const DB_SOURCE = readFileSync(path.join(here, '..', 'src', 'db.js'), 'utf8').replace(/\r\n/g, '\n');

function normalizeSql(text) {
  return text.replace(/\/\*[\s\S]*?\*\//g, ' ').replace(/--.*$/gm, ' ').replace(/\s+/g, ' ').trim();
}

function splitStatements(sqlText) {
  const text = sqlText.replace(/--.*$/gm, ' ');
  const statements = [];
  let current = '';
  let inDollar = false;
  for (let i = 0; i < text.length; i += 1) {
    if (text.startsWith('$$', i)) {
      inDollar = !inDollar;
      current += '$$';
      i += 1;
      continue;
    }
    if (text[i] === ';' && !inDollar) {
      if (current.trim() !== '') statements.push(normalizeSql(current));
      current = '';
      continue;
    }
    current += text[i];
  }
  if (current.trim() !== '') statements.push(normalizeSql(current));
  return statements;
}

describe('migration 139: sc500_access', () => {
  it('139 var, çalıştırıcı için güvenli, numara yinelenmez', () => {
    const list = listMigrations(DEFAULT_MIGRATIONS_DIR);
    const entry = list.find((m) => m.number === 139);
    assert.ok(entry, '139 numaralı migration yok');
    assert.equal(entry.file, '139_sc500_access.sql');
    assert.equal(list.filter((m) => m.number === 139).length, 1);
    assert.deepEqual(findUnsafeStatements(MIGRATION), []);
  });

  it('SC500_ACCESS_DDL migration 139 ile aynı ifadeleri taşır (+ platform_modules seed)', () => {
    const fromMigration = splitStatements(MIGRATION);
    assert.equal(fromMigration.length, SC500_ACCESS_DDL_ORDER.length + 1);
    assert.deepEqual(
      fromMigration.slice(0, SC500_ACCESS_DDL_ORDER.length),
      SC500_ACCESS_DDL_ORDER.map((name) => normalizeSql(SC500_ACCESS_DDL[name])),
    );
    assert.match(
      fromMigration[fromMigration.length - 1],
      /INSERT INTO platform_modules \(module_code, is_active, updated_at\) VALUES \('sc500_access', FALSE, NOW\(\)\) ON CONFLICT \(module_code\) DO NOTHING/,
    );
  });

  it('ekleyici ve idempotent: DROP / UPDATE / DELETE / TRUNCATE yok', () => {
    const all = normalizeSql(MIGRATION);
    assert.ok(!/\b(DROP|TRUNCATE|UPDATE|DELETE FROM)\b/i.test(all));
    const alters = [...new Set(all.match(/ALTER TABLE (\w+)/g) ?? [])];
    for (const stmt of alters) {
      assert.match(stmt, /^ALTER TABLE sc500_/);
    }
  });

  it('db.js ensureSc500AccessSchema çağrısını tek kez içerir', () => {
    assert.match(DB_SOURCE, /import \{ ensureSc500AccessSchema \} from '\.\/modules\/sc500_access_schema\.js';/);
    const calls = [...DB_SOURCE.matchAll(/await ensureSc500AccessSchema\(client\);/g)];
    assert.equal(calls.length, 1);
    assert.ok(calls[0].index > DB_SOURCE.indexOf('await ensureParkingAccessSchema(client);'));
    assert.ok(calls[0].index < DB_SOURCE.indexOf('await runPeopleBackfill(client);'));
  });

  it('ensureSc500AccessSchema: her şey varsa sıfır DDL gönderir', async () => {
    const queries = [];
    const fakeClient = {
      query: async (sql, params) => {
        queries.push({ sql, params });
        if (sql.includes('to_regclass')) {
          return {
            rows: [{
              tables: params[0],
              indexes: params[1],
              fks: [
                'sc500_bridges.sc500_bridges_site_code_fkey',
                'sc500_bridges.sc500_bridges_created_by_fkey',
                'sc500_bridge_devices.sc500_bridge_devices_site_code_fkey',
                'sc500_bridge_devices.sc500_bridge_devices_bridge_id_fkey',
                'sc500_bridge_devices.sc500_bridge_devices_door_id_fkey',
                'sc500_enrollments.sc500_enrollments_site_code_fkey',
                'sc500_enrollments.sc500_enrollments_person_id_fkey',
                'sc500_enrollments.sc500_enrollments_user_code_fkey',
                'sc500_bridge_events.sc500_bridge_events_site_code_fkey',
                'sc500_bridge_events.sc500_bridge_events_bridge_id_fkey',
                'sc500_bridge_events.sc500_bridge_events_door_id_fkey',
                'sc500_bridge_commands.sc500_bridge_commands_site_code_fkey',
                'sc500_bridge_commands.sc500_bridge_commands_bridge_id_fkey',
                'sc500_bridge_commands.sc500_bridge_commands_requested_by_fkey',
              ],
            }],
          };
        }
        return { rows: [] };
      },
    };
    await ensureSc500AccessSchema(fakeClient);
    assert.equal(queries.length, 1);
  });
});
