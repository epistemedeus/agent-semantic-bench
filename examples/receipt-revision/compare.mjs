// Two snapshots of one order line. Values are cents. No network or payment code.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';

export const fixture = JSON.parse(readFileSync(new URL('order.json', import.meta.url), 'utf8'));
const units = n => Number.isSafeInteger(n) && n >= 0;

function inputs(order, basis) {
  const { currency, ordered_units, cents_per_unit: rate, receipts, invoices } = order;
  assert.equal(currency, 'USD');
  assert.ok(units(rate) && rate && units(ordered_units) && units(ordered_units * rate));
  const lots = new Map();
  for (const { id, accepted } of receipts) {
    assert.ok(typeof id === 'string' && id && units(accepted) && !lots.has(id), 'invalid receipt');
    lots.set(id, accepted);
  }
  const docs = new Map(), linked = new Set();
  for (const inv of invoices) {
    assert.ok(!docs.has(inv.id) && units(inv.units), 'invalid invoice');
    if (basis === 'receipt') {
      assert.ok(lots.has(inv.receipt), 'missing receipt allocation');
      assert.ok(!linked.has(inv.receipt), 'repeated allocation');
      assert.equal(lots.get(inv.receipt), inv.units, 'initial match required');
      linked.add(inv.receipt);
    }
    docs.set(inv.id, inv);
  }
  assert.ok(lots.size === 2 && docs.size === 2 && docs.has('A') && docs.has('B'));
  const a = docs.get('A'), b = docs.get('B');
  assert.equal(a.units + b.units, ordered_units);
  assert.equal([...lots.values()].reduce((x,y) => x+y,0), ordered_units);
  assert.equal(a.paid_cents, a.units * rate);
  assert.equal(b.paid_cents, 0);
  return { lots, a, b, rate };
}

// Each case is a fresh read of a corrected receipt snapshot, never a second debit.
export function compare(order, correction, basis) {
  const { lots, a, b, rate } = inputs(order, basis);
  const { decrease_by: count, receipt } = correction;
  assert.ok(units(count));
  assert.ok(receipt === null || lots.has(receipt), 'unrecognized receipt');
  assert.ok(['receipt', 'pool'].includes(basis), 'choose an allocation basis');
  // One correction affects at most one receipt. An unassigned correction can
  // describe either feasible history. Preserve those alternatives as pairs.
  const options = receipt === null && count ? [...lots.keys()].sort() : [receipt];
  const results = new Map();
  for (const choice of options) {
    if (choice !== null && lots.get(choice) < count) continue;
    const now = new Map(lots);
    if (choice !== null) now.set(choice, now.get(choice) - count);
    const total = (order.ordered_units - count) * rate;
    const onA = basis === 'pool' ? Math.min(total, a.paid_cents) : now.get(a.receipt) * rate;
    const onB = total - onA;
    const row = {
      accepted_value: total,
      paid_above_support_A: a.paid_cents - onA,
      supported_B: onB,
      unsupported_B: b.units * rate - onB
    };
    results.set(JSON.stringify(row), row);
  }
  assert.ok(results.size, 'correction exceeds a receipt');
  return [...results.values()];
}

if (process.argv[1] && pathToFileURL(process.argv[1]).href === import.meta.url) {
  const columns = ['case','basis','possibility','accepted_value','paid_above_support_A','supported_B','unsupported_B'];
  console.log(columns.join(','));
  for (const c of fixture.cases) {
    assert.match(c.id, /^[a-z][a-z0-9_]*$/);
    for (const basis of ['receipt','pool']) {
      const outcomes = compare(fixture, c, basis);
      outcomes.forEach((r,i) => console.log([c.id,basis,i+1,...columns.slice(3).map(k => r[k])].join(',')));
    }
  }
}
