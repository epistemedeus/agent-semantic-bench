// Offline acceptance example for asleugim/erp-sidecar #37.
// Run from a trusted built checkout. All rows and the decision are fictional.
import assert from 'node:assert/strict'
import { resolve } from 'node:path'
import { pathToFileURL } from 'node:url'
import { isDeepStrictEqual as same } from 'node:util'

const load = name => import(pathToFileURL(resolve('dist', name)).href)
const tenant = 'demo'
const day = '2026-12-29'
const split = [40, 60]
const cents = n => Math.round(n * 100)
const sum = amounts => amounts.reduce((a, b) => a + b, 0)
const offline = () => { throw Error('Network disabled in this fixture') }

const args = process.argv.slice(2)
if (args.length === 0) {
  const { SqliteStore } = await load('storage/sqlite-store.js')
  await exercise(new SqliteStore(':memory:'))
} else if (same(args, ['--postgres'])) {
  const { withScratchPostgres } = await import('./postgres.mjs')
  await withScratchPostgres(exercise)
} else {
  throw Error('Only the optional --postgres flag is supported')
}
console.log('PASS. Rejecting P for O3 leaves Q open. No allocation made.')

// The only writes are synthetic inputs to the local store.
async function exercise(store) {
  try {
    await store.init()
    const { MercadoPagoService } = await load('modules/mercadopago-service.js')
    const service = new MercadoPagoService({}, store, {}, offline)
    await scenario(store, service)
  } finally {
    await store.close()
  }
}

// Limit the question to one order or a pair with exactly the same cent total.
function explanations(payment, unpaid) {
  const possible = []
  const paid = cents(payment.transactionAmount)
  for (const [i, a] of unpaid.entries()) {
    const first = cents(a.order_total)
    if (first === paid) possible.push([a.order_number])
    for (const b of unpaid.slice(i + 1)) {
      if (first + cents(b.order_total) === paid) {
        possible.push([a.order_number, b.order_number])
      }
    }
  }
  return possible
}

async function scenario(store, service) {
  function order(id, total) {
    return store.upsertOrder({
      tenantId: tenant, id, numero: 'O' + id, total, dataPedido: day,
      contatoId: null, contatoNome: '', contatoDocumento: '', situacaoId: null,
      situacaoValor: '', codigoRastreamento: '', nfeChave: '', nfeNumero: '',
      rawJson: '{}', syncedAt: id
    })
  }

  function pix(id, amount, ref = '', status = 'approved', tenantId = tenant, currencyId = 'BRL') {
    return store.upsertPayment({
      id, tenantId, provider: 'bacen-pix', externalReference: ref, status,
      statusDetail: '', paymentMethodId: 'pix', paymentTypeId: 'bank_transfer',
      transactionAmount: amount, netReceivedAmount: amount, feeAmount: 0, currencyId,
      dateApproved: day + 'T12:00:00Z', payerEmail: '', payerDocument: '',
      rawJson: '{}', syncedAt: 1
    })
  }

  // Read the order view and the receipt list separately. Never infer a join.
  async function inspect() {
    const { rows, summary } = await service.getReconciliationSummary(tenant)
    const payments = await store.listPayments(tenant, { limit: 200 })
    assert.ok(rows.length < 200 && payments.length < 200, 'Expected one small page')
    assert.ok(rows.every(o => o.tenant_id === tenant && o.data_pedido === day))
    const eligible = payments.filter(p => p.tenantId === tenant &&
      p.provider === 'bacen-pix' && p.status === 'approved' &&
      p.currencyId === 'BRL' && p.dateApproved.startsWith(day))
    const unpaid = rows.filter(o => o.reconciliation_status === 'UNPAID_IN_GATEWAY')
      .sort((a, b) => a.order_id - b.order_id)
    const matched = rows.filter(o => o.reconciliation_status === 'MATCHED_PAID')
      .map(o => [o.payment_id, o.order_number]).sort()
    assert.equal(matched.length, summary.matchedPaid)
    const review = eligible.filter(p => !p.externalReference.trim())
      .sort((a, b) => a.id.localeCompare(b.id))
      .map(p => ({ payment: p.id, possible: explanations(p, unpaid) }))
    return {
      orderCents: sum(rows.map(o => cents(o.order_total))),
      approvedCents: sum(eligible.map(p => cents(p.transactionAmount))),
      reportedCents: cents(summary.totalGrossPaid), matched,
      unpaid: unpaid.map(o => o.order_number), review
    }
  }

  // One in-memory decision. Check fresh evidence even if the caller has an old list.
  async function reject(payment, orders, tenantId = tenant, currencyId = 'BRL') {
    const { review } = await inspect()
    const row = review.find(r => r.payment === payment)
    if (tenantId !== tenant || currencyId !== 'BRL' ||
        !row?.possible.some(group => same(group, orders))) {
      throw Error('No current candidate in scope')
    }
    const rejected = { tenantId, currencyId, payment, orders }
    const open = review.map(row => ({
      payment: row.payment,
      possible: row.possible.filter(group =>
        row.payment !== payment || !same(group, orders))
    }))
    return { rejected, open }
  }

  await order(1, split[0])
  await order(2, split[1])
  await order(3, 100)
  await order(4, 30)
  await pix('R', 30, 'O4')
  await pix('P', 100)
  await pix('Q', 100)
  await pix('other', 100, '', 'approved', 'other-tenant')
  await pix('P', 100, 'O3', 'approved', 'other-tenant')
  await pix('pending', 100, '', 'pending')
  await pix('disputed', 100, '', 'charged_back')
  await pix('currency-control', 100, '', 'approved', tenant, 'USD')

  const pair = ['O1', 'O2']
  const both = [pair, ['O3']]
  const baseline = await inspect()
  assert.deepEqual(baseline, {
    orderCents: 23000, approvedCents: 23000, reportedCents: 3000,
    matched: [['R', 'O4']], unpaid: ['O1', 'O2', 'O3'],
    review: [{ payment: 'P', possible: both }, { payment: 'Q', possible: both }]
  })
  await pix('P', 100)
  assert.deepEqual(await inspect(), baseline)
  assert.equal((await store.getPaymentById('other-tenant', 'P')).externalReference, 'O3')
  console.log(JSON.stringify({ stage: 'replay', ...baseline }))

  const blocked = (...args) => assert.rejects(reject(...args), /No current candidate in scope/)
  for (const id of ['other', 'pending', 'disputed', 'currency-control', 'unknown', 'R']) {
    await blocked(id, ['O3'])
  }
  await blocked('P', ['O3'], 'other-tenant')
  await blocked('P', ['O3'], tenant, 'USD')
  await blocked('Q', ['O9'])
  await blocked('P', ['O1'])

  const { rejected, open } = await reject('P', ['O3'])
  assert.deepEqual(rejected, {
    tenantId: tenant, currencyId: 'BRL', payment: 'P', orders: ['O3']
  })
  assert.deepEqual(open, [
    { payment: 'P', possible: [pair] }, { payment: 'Q', possible: both }
  ])
  const current = await inspect()
  assert.deepEqual(current, baseline)
  console.log(JSON.stringify({ stage: 'rejection', rejected, open, matched: current.matched }))

  // Recompute from the store without applying the rejection. O3 must disappear anyway.
  await pix('Q', 100, 'O3')
  const referenced = await inspect()
  assert.deepEqual(referenced, {
    orderCents: 23000, approvedCents: 23000, reportedCents: 13000,
    matched: [['Q', 'O3'], ['R', 'O4']], unpaid: pair,
    review: [{ payment: 'P', possible: [pair] }]
  })
  await blocked('P', ['O3'])
  await blocked('Q', ['O3'])
  console.log(JSON.stringify({ stage: 'reference', ...referenced }))

  await pix('P', 100, '', 'charged_back')
  assert.equal((await store.getPaymentById(tenant, 'P')).status, 'charged_back')
  const reversed = await inspect()
  assert.deepEqual(reversed, { ...referenced, approvedCents: 13000, review: [] })
  assert.equal((await store.getPaymentById('other-tenant', 'P')).status, 'approved')
  await blocked('P', pair)
  console.log(JSON.stringify({ stage: 'chargeback', ...reversed }))

  await pix('S', 99.99)
  const short = await inspect()
  assert.deepEqual(short, {
    ...reversed, approvedCents: 22999, review: [{ payment: 'S', possible: [] }]
  })
  await blocked('S', pair)
  console.log(JSON.stringify({ stage: 'one-cent-short', review: short.review }))
}
