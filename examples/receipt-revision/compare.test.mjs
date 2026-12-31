import test from 'node:test';
import assert from 'node:assert/strict';
import { compare, fixture } from './compare.mjs';
import { readFileSync } from 'node:fs';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const [start,first,second,unknown] = fixture.cases;
const posted = (correction, basis = 'receipt', order = fixture) => compare(order, correction, basis);
const known = (a, b, held) => ({
  accepted_value: 45000, paid_above_support_A: a, supported_B: b, unsupported_B: held
});
const onA = known(5000,20000,0), onB = known(0,15000,5000);

test('fully covered before the correction', () => {
  assert.deepEqual(posted(start), [{...onA, accepted_value:50000, paid_above_support_A:0}]);
});
test('a correction on a paid receipt reopens A', () => {
  assert.deepEqual(posted(first), [onA]);
});
test('a correction on the open invoice affects B', () => {
  assert.deepEqual(posted(second), [onB]);
});
test('a missing receipt reference leaves the two histories intact', () => {
  assert.deepEqual(posted(unknown), [onA,onB]);
});
test('a pool explicitly applying paid units first yields a single result', () => {
  for (const change of [first,second,unknown]) assert.deepEqual(posted(change,'pool'),[onB]);
});
test('row order and a second read do not alter a result', () => {
  const order=structuredClone(fixture);
  order.receipts.reverse();
  order.invoices.reverse();
  for (const c of order.cases) {
    const expected = posted(c);
    assert.deepEqual(posted(c,'receipt',order), expected);
    assert.deepEqual(posted(c,'receipt',order), expected);
  }
});
test('a new quantity can rule out one history', () => {
  assert.deepEqual(posted({...unknown,decrease_by:5}), [
    { accepted_value:25000, paid_above_support_A:25000, supported_B:20000, unsupported_B:0 }
  ]);
});
test('stop on invalid keys or ambiguous allocations', () => {
  assert.throws(()=>posted({...first,receipt:'X'}),/unrecognized/);
  assert.throws(()=>posted({...second,decrease_by:5}),/exceeds/);
  const order=structuredClone(fixture);
  order.invoices[1].receipt=order.invoices[0].receipt;
  assert.throws(()=>posted(first,'receipt',order),/repeated/);
  assert.throws(()=>posted(first,'unspecified'),/choose/);
});
test('downloaded table matches the executable', () => {
  const run=execFileSync(process.execPath,[fileURLToPath(new URL('compare.mjs',import.meta.url))],{encoding:'utf8'});
  const saved=readFileSync(new URL('findings.csv',import.meta.url),'utf8');
  assert.equal(run.trim().replaceAll('\r\n','\n'), saved.trim().replaceAll('\r\n','\n'));
});
test('missing invoice allocation is distinct from a missing correction reference', () => {
  const order = structuredClone(fixture);
  delete order.invoices[0].receipt;
  assert.throws(()=>posted(first,'receipt',order), /missing receipt allocation/);
  assert.deepEqual(posted(first,'pool',order),[onB]);
});
test('with equal-sized lots the attachment, not the size or order, determines the gap', () => {
  const order = structuredClone(fixture);
  for (const r of order.receipts) r.accepted = 5;
  for (const b of order.invoices) b.units = 5;
  order.invoices[0].paid_cents = 25000;
  assert.deepEqual(posted(first,'receipt',order),[known(5000,25000,0)]);
  [order.invoices[0].receipt, order.invoices[1].receipt] = ['R2','R1'];
  assert.deepEqual(posted(first,'receipt',order),[known(0,20000,5000)]);
});
