// One fictional shop, one contract. The keys P, A and R stand for three
// X-Shopify-Webhook-Id values. No network, shop, credentials or side effects.
import assert from 'node:assert/strict';

const live = { status: 'active', revision_id: '101' };
const pause = { status: 'paused', revision_id: '101' };
const previous = { status: 'active', revision_id: '102' };

// What the webhook says, and what a current read would say at that step.
// A failed read must be retried. The duplicate needs no second write.
const immediate = process.argv.includes('--first-read-works');
const events = [
  ['P', pause, immediate ? pause : null, immediate ? 'first read succeeds' : 'read unavailable'],
  ['P', pause, pause, immediate ? 'repeat' : 'retry succeeds'],
  ['P', pause,    pause, 'duplicate'],
  ['A', previous, pause, 'late active message'],
  ['R', live,     live,  'new activation'],
];

function play(decide) {
  const done = new Set();
  const changes = [];
  let saved = live;
  const trace = events.map(([id, payload, current, step]) => {
    const before = saved.status;
    const result = done.has(id) ? 'duplicate' :
      decide({ saved, payload, current });
    if (result !== 'retry' && result !== 'duplicate') {
      saved = result;
      done.add(id);  // In memory only. No worker restart in this example.
    }
    if (saved.status !== before) changes.push([id, saved.status]);
    return [step, saved.status, saved.revision_id];
  });
  return { trace, changes };
}

const byRevision = play(({ saved, payload }) =>
  payload.revision_id === saved.revision_id ? saved : payload);
const earlyDone = play(({ saved, current }) => current ?? saved);
const byRead = play(({ current }) => current ?? 'retry');
const byArrival = play(({ payload }) => payload);

console.log('Decision'.padEnd(24), 'Same rev?  Lost retry Arrival    Read');
for (const [i, row] of byRead.trace.entries()) {
  const status = [byRevision, earlyDone, byArrival, byRead].map(
    run => run.trace[i][1].padEnd(10));
  console.log(row[0].padEnd(24), ...status);
}

// Use these checkpoints to test your own decision rule in play().
assert.deepEqual(byRead.trace.map(row => row.slice(1)), [
  [immediate ? 'paused' : 'active', '101'], ['paused', '101'], ['paused', '101'],
  ['paused', '101'], ['active', '101'],
]);
assert.deepEqual(byRead.changes, [['P', 'paused'], ['R', 'active']]);
assert.equal(byRevision.trace[1][1], 'active');
assert.equal(earlyDone.trace[1][1], immediate ? 'paused' : 'active');
assert.equal(byArrival.trace[3][1], 'active');
for (const run of [byRevision, earlyDone, byArrival, byRead]) {
  assert.deepEqual(run.trace.at(-1).slice(1), ['active', '101']);
}
