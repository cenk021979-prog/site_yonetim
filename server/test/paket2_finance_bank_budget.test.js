// Paket 2 regresyon testleri: K6, M9, M10, C16, C17, C18, C19, C20, M8, M11, M12.
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';

process.env.JWT_SECRET ||= 'test-secret-test-secret-test-secret-123456';

const { m1Ctes } = await import('../src/modules/finance_m1.js');
const { prepareApartment, lateFeeForApartment } = await import('../src/modules/finance_late_fee_calc.js');
const { residentView, residentEntryOf } = await import('../src/modules/finance_resident_view.js');
const { percentCell } = await import('../src/modules/finance_export_tables.js');
const { rateBp } = await import('../src/modules/finance_reports.js');
const { mapProject } = await import('../src/modules/budget_service.js');
const { loadTenantIntervals } = await import('../src/modules/finance_proration_service.js');
const { loadFundBook, summarizeBook } = await import('../src/modules/finance_funds_service.js');
const { listImports } = await import('../src/modules/bank_import_service.js');
const { unclassifyLine } = await import('../src/modules/bank_line_service.js');
const { revertOpeningRun } = await import('../src/modules/finance_opening.js');
const { getSummary } = await import('../src/modules/finance_read_service.js');
const { pool } = await import('../src/db.js');

const norm = (s) => String(s).replace(/\s+/g, ' ').trim();
const ok = (rows = [], rowCount = rows.length) => ({ rows, rowCount });

describe('Paket 2: M11 negatif yüzde ve yarım uzağa yuvarlama', () => {
  it('percentCell negatif baz puanı doğru işaretler', () => {
    assert.equal(percentCell(-5), -0.05);
    assert.equal(percentCell(-1234), -12.34);
    assert.equal(percentCell(0), 0);
    assert.equal(percentCell(5), 0.05);
    assert.equal(percentCell(1250), 12.5);
    assert.equal(percentCell(null), null);
  });

  it('rateBp negatif paylarda simetrik yuvarlar', () => {
    assert.equal(rateBp(-1n, 20000n), -1);
    assert.equal(rateBp(-5n, 100n), -500);
    assert.equal(rateBp(-1n, 20001n), 0);
    assert.equal(rateBp(1n, 20000n), 1);
    assert.equal(rateBp(5n, 0n), null);
  });
});

describe('Paket 2: C17 budget_service yerel tarih formatı', () => {
  it('Europe/Istanbul gece yarısı Date nesnesini bir gün geri kaydırmaz', () => {
    // 2026-12-28 00:00:00 local Date
    const localMidnight = new Date(2026, 11, 28, 0, 0, 0);
    const dto = mapProject({
      id: '1',
      year: 2026,
      title: 'Test',
      status: 'taslak',
      is_provisional: true,
      provisional_start: localMidnight,
      provisional_until: new Date(2026, 11, 31, 0, 0, 0),
      notified_at: localMidnight,
      objection_days: 15,
      objection_ends: new Date(2027, 0, 12, 0, 0, 0),
    }, '2026-12-28');
    assert.equal(dto.provisional_start, '2026-12-28');
    assert.equal(dto.provisional_until, '2026-12-31');
    assert.equal(dto.notified_at, '2026-12-28');
    assert.equal(dto.objection_ends, '2027-01-12');
  });
});

describe('Paket 2: C16 kıst aidat responsible_party = owner koruması', () => {
  it('loadTenantIntervals sorgusu apartments.responsible_party <> owner filtresi içerir', async () => {
    let seen = '';
    const db = {
      query: async (sql) => {
        seen = norm(sql);
        return ok([]);
      },
    };
    await loadTenantIntervals(db, 1, [5], '2026-11-01');
    assert.match(seen, /INNER JOIN apartments a ON a\.id = r\.apartment_id AND a\.site_code = r\.site_code/);
    assert.match(seen, /COALESCE\(a\.responsible_party, 'tenant'\) <> 'owner'/);
  });
});

describe('Paket 2: C19 iade satırları (source_kind = refund) borç kalemi değil ödeme düşümüdür', () => {
  it('m1Ctes iadeyi items yerine pay CTEsinde netleştirir', () => {
    const sql = norm(m1Ctes('$1', '$2'));
    assert.match(sql, /COALESCE\(l\.source_kind, ''\) <> 'refund'/);
    assert.match(sql, /l\.kind = 'payment' OR \(l\.kind = 'charge' AND l\.source_kind = 'refund'\)/);
  });

  it('prepareApartment ve lateFeeForApartment iadeyi gecikme tabanına sokmaz', () => {
    // 1000 ödeme (gün 1), 1000 iade (gün 5), sonra 1000 borç (gün 10, vade gün 10)
    // İade günü 5'te ödemeyi nötrlediği için borç gün 10'da açık olmalı ve iade kendisi borç olarak faiz üretmemeli.
    const rows = [
      { id: 1, kind: 'payment', amount: -100000n, entryDay: 1, dueDay: null, lateFee: false, reversesId: null },
      { id: 2, kind: 'charge', sourceKind: 'refund', amount: 100000n, entryDay: 5, dueDay: 5, lateFee: false, reversesId: null },
      { id: 3, kind: 'charge', amount: 100000n, entryDay: 10, dueDay: 10, lateFee: false, reversesId: null },
    ];
    const prepared = prepareApartment(rows, 0);
    assert.equal(prepared.items.length, 1);
    assert.equal(prepared.items[0].id, 3);
    assert.equal(prepared.pays.length, 2);
    const res = lateFeeForApartment(rows, { p1: 1, p2: 15, graceDays: 0, rateBp: 500, divisor: 30 });
    assert.ok(res.base > 0n);
    // Ayrıca borç yoksa tek başına iade hiç faiz üretmez
    const onlyRefund = lateFeeForApartment(rows.slice(0, 2), { p1: 1, p2: 30, graceDays: 0, rateBp: 500, divisor: 30 });
    assert.equal(onlyRefund.base, 0n);
    assert.equal(onlyRefund.fee, 0n);
  });

  it('residentView iadeyi borç satırı (lines) olarak göstermez ve net ödemeden düşer', () => {
    const entries = [
      residentEntryOf({ id: '1', kind: 'payment', amount_minor: '-5000', anchor: '2026-01-01', entry_date: '2026-01-01', due_date: null }),
      residentEntryOf({ id: '2', kind: 'charge', source_kind: 'refund', amount_minor: '1500', anchor: '2026-02-01', entry_date: '2026-02-01', due_date: '2026-02-01' }),
      residentEntryOf({ id: '3', kind: 'charge', amount_minor: '4000', anchor: '2026-03-01', entry_date: '2026-03-01', due_date: '2026-03-15' }),
    ];
    const view = residentView(entries, { since: null, today: '2026-04-01' });
    assert.equal(view.balance, 500n);
    assert.deepEqual(view.lines.map((l) => [l.id, l.remaining]), [[3, 500n]]);
  });
});

describe('Paket 2: C18 kasa defteri eşlenmemiş/devir alacağı iadesinde dengededir', () => {
  it('eşlenmemiş alacak iadesi operating adjustment olarak yansır ve balanced = true kalır', async () => {
    const db = {
      query: async (sql) => {
        const q = norm(sql);
        if (q.includes('FROM ledger_entries l')) return ok([]);
        if (q.includes("kind = 'collection'")) return ok([]);
        if (q.includes('FROM account_movements m')) {
          return ok([
            { id: '1', kind: 'opening', amount_minor: '100000', movement_date: '2026-01-01', account_id: '1', account_name: 'Kasa', ledger_entry_id: null, original_kind: null, original_ledger_entry_id: null },
            { id: '2', kind: 'refund', amount_minor: '-25000', movement_date: '2026-02-01', account_id: '1', account_name: 'Kasa', ledger_entry_id: '99', original_kind: null, original_ledger_entry_id: null },
          ]);
        }
        if (q.includes('FROM expenses e')) return ok([]);
        if (q.includes('FROM finance_fund_transfers')) return ok([]);
        throw new Error(`Unexpected SQL: ${q}`);
      },
    };
    const book = await loadFundBook(db, 1);
    const s = summarizeBook(book, { from: null, to: '2026-03-01' });
    assert.equal(s.balanceOf(s.funds.operating), 75000n);
    assert.equal(s.accountsTotal, 75000n);
    assert.equal(s.accountsTotal - (s.balanceOf(s.funds.operating) + s.balanceOf(s.funds.capital) + s.advance), 0n);

    // İade ters çevrildiğinde de net 0 ve dengede
    const dbRev = {
      query: async (sql) => {
        const q = norm(sql);
        if (q.includes('FROM ledger_entries l')) return ok([]);
        if (q.includes("kind = 'collection'")) return ok([]);
        if (q.includes('FROM account_movements m')) {
          return ok([
            { id: '1', kind: 'opening', amount_minor: '100000', movement_date: '2026-01-01', account_id: '1', account_name: 'Kasa', ledger_entry_id: null, original_kind: null, original_ledger_entry_id: null },
            { id: '2', kind: 'refund', amount_minor: '-25000', movement_date: '2026-02-01', account_id: '1', account_name: 'Kasa', ledger_entry_id: '99', original_kind: null, original_ledger_entry_id: null },
            { id: '3', kind: 'reversal', amount_minor: '25000', movement_date: '2026-02-02', account_id: '1', account_name: 'Kasa', ledger_entry_id: null, original_kind: 'refund', original_ledger_entry_id: '99' },
          ]);
        }
        if (q.includes('FROM expenses e')) return ok([]);
        if (q.includes('FROM finance_fund_transfers')) return ok([]);
        throw new Error(`Unexpected SQL: ${q}`);
      },
    };
    const bookRev = await loadFundBook(dbRev, 1);
    const sRev = summarizeBook(bookRev, { from: null, to: '2026-03-01' });
    assert.equal(sRev.balanceOf(sRev.funds.operating), 100000n);
    assert.equal(sRev.accountsTotal, 100000n);
  });
});

describe('Paket 2: M10 bank_import_service tarih formatı, K6/M9 bank_line_service, C20 revertOpeningRun, M8 getSummary', () => {
  it('listImports Date nesnelerini YYYY-MM-DD (yerel) döndürür', async () => {
    const orig = pool.query;
    pool.query = async () => ok([{
      id: '7',
      account_id: '1',
      account_name: 'Banka',
      format: 'csv',
      file_name: 'test.csv',
      line_count: 1,
      duplicate_count: 0,
      status: 'active',
      statement_from: new Date(2026, 11, 1, 0, 0, 0),
      statement_to: new Date(2026, 11, 28, 0, 0, 0),
      created_at: new Date(),
      reverted_at: null,
    }]);
    try {
      const res = await listImports(1);
      assert.equal(res.imports[0].statement_from, '2026-12-01');
      assert.equal(res.imports[0].statement_to, '2026-12-28');
    } finally {
      pool.query = orig;
    }
  });

  it('unclassifyLine UTC yerine İstanbul tarihini kullanır ve monotonic key üretir', async () => {
    const origQuery = pool.query;
    const origConnect = pool.connect;
    const keys = [];
    const dates = [];
    const line = {
      id: '15', import_id: '1', account_id: '5', line_no: 1, value_date: '2026-12-27',
      amount_minor: '-5000', description: 'Masraf', counterparty_name: null, counterparty_iban: null,
      bank_reference: null, status: 'classified', match_method: null, suggested_apartment_id: null,
      suggested_party: null, ledger_entry_id: null, expense_id: null, movement_id: '42', transfer_id: null,
      classification: 'bank_fee', note: null, decided_at: new Date('2026-12-27T21:00:00Z'), unit_label: null, block_name: null,
    };
    const fakeQuery = async (sql, params = []) => {
      const q = norm(sql);
      if (/^(BEGIN|COMMIT|ROLLBACK|SAVEPOINT |RELEASE SAVEPOINT |ROLLBACK TO SAVEPOINT )/.test(q)) return ok();
      if (/pg_advisory_xact_lock/.test(q)) return ok();
      if (/FOR KEY SHARE$/.test(q) && !/FROM finance_accounts/.test(q)) return ok([{ site_code: 1, user_code: 20001 }]);
      if (/SELECT enabled FROM site_modules/.test(q)) return ok([{ enabled: true }]);
      if (/FROM bank_statement_lines l/.test(q)) return ok([line]);
      if (/FROM finance_accounts/.test(q)) return ok([{ id: '5', name: 'Banka', kind: 'bank', is_active: true, opening_date: '2020-01-01', opening_balance_minor: '0' }]);
      if (/FROM finance_period_closures/.test(q)) return ok([]);
      if (/FROM account_movements WHERE site_code = \$1 AND idempotency_key/.test(q)) {
        keys.push(params[1]);
        return ok([]);
      }
      if (/INSERT INTO account_movements/.test(q)) {
        dates.push(params[3]);
        return ok([{ id: '99', movement_date: params[3], amount_minor: params[2], kind: 'adjustment', reason_code: 'bank_fee' }]);
      }
      if (/FROM account_movements m/.test(q)) {
        return ok([{ id: '99', kind: 'adjustment', amount_minor: '5000', movement_date: '2026-12-28', period: '2026-12-01', reverses_movement_id: null, reversed_by_movement_id: null, reason_code: 'bank_fee', note: null, label: null }]);
      }
      if (/UPDATE bank_statement_lines/.test(q)) {
        assert.match(q, /status IN \('classified', 'ignored'\)/);
        return ok([], 1);
      }
      if (/INSERT INTO audit_log/.test(q)) return ok();
      throw new Error(`Unexpected SQL: ${q}`);
    };
    pool.query = fakeQuery;
    pool.connect = async () => ({ query: fakeQuery, release() {} });
    try {
      // 2026-12-27T22:30:00Z = 2026-12-28 01:30 İstanbul!
      await unclassifyLine({ siteCode: 1, rawId: '15', actor: { user_code: 20001, role: 'site_manager', full_name: 'Yönetici' }, now: new Date('2026-12-27T22:30:00Z') });
      assert.equal(keys[0], `bl:15:undo:${Date.parse('2026-12-27T21:00:00Z')}`);
      assert.equal(dates[0], '2026-12-28');
    } finally {
      pool.query = origQuery;
      pool.connect = origConnect;
    }
  });

  it('revertOpeningRun onaylı iade varken alacaklı devri geri almayı 409 REFUND_BLOCKS_PAYMENT_CHANGE ile reddeder', async () => {
    const origQuery = pool.query;
    const origConnect = pool.connect;
    const fakeQuery = async (sql) => {
      const q = norm(sql);
      if (/^(BEGIN|COMMIT|ROLLBACK)$/.test(q)) return ok();
      if (/pg_advisory_xact_lock/.test(q)) return ok();
      if (/SELECT site_code FROM sites/.test(q)) return ok([{ site_code: 1 }]);
      if (/SELECT enabled FROM site_modules/.test(q)) return ok([{ enabled: true }]);
      if (/FROM bulk_import_runs r/.test(q)) return ok([{ id: '5', created_at: new Date(), row_count: 1, counts: {}, reverted_at: null, reversed_count: null, idempotency_key: null }]);
      if (/FROM finance_opening_reverts/.test(q)) return ok([]);
      if (/SELECT DISTINCT l\.apartment_id, COALESCE/.test(q)) return ok([{ apartment_id: '11', account_party: 'owner' }]);
      if (/SELECT DISTINCT l\.apartment_id FROM/.test(q)) return ok([{ apartment_id: '11' }]);
      if (/SELECT id FROM apartments/.test(q)) return ok();
      if (/FROM finance_refunds/.test(q)) return ok([{ '?column?': 1 }]);
      throw new Error(`Unexpected SQL: ${q}`);
    };
    pool.query = fakeQuery;
    pool.connect = async () => ({ query: fakeQuery, release() {} });
    try {
      await assert.rejects(
        () => revertOpeningRun({
          siteCode: 1,
          rawRunId: '5',
          actor: { user_code: 20001, role: 'site_manager', full_name: 'Yönetici' },
          body: { reason: 'Geri al', idempotency_key: 'test-key-0001', expected_count: 1, expected_total_minor: 0, expected_credit_total_minor: 1000 },
        }),
        { code: 'REFUND_BLOCKS_PAYMENT_CHANGE', statusCode: 409 },
      );
    } finally {
      pool.query = origQuery;
      pool.connect = origConnect;
    }
  });

  it('getSummary period_sums devir satırlarını (opening) hariç tutar', async () => {
    const queries = [];
    const db = {
      query: async (sql) => {
        const q = norm(sql);
        queries.push(q);
        if (q.includes('finance_period_closures')) return ok([]);
        return ok([{ balance_total: '0', debt_total: '0', credit_total: '0', debtor_count: '0', charged: '0', collected: '0' }]);
      },
    };
    await getSummary(1, new Date('2026-12-28T09:00:00Z'), db);
    assert.match(queries[1], /COALESCE\(source_kind, ''\) <> 'opening'/);
    assert.match(queries[1], /NOT IN \('refund', 'liability_transfer'\)/);
  });
});
