// Optional Unix helper for unmatched.mjs. No server or connection input.
import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { appendFileSync, existsSync, mkdtempSync, rmSync } from 'node:fs'
import { resolve } from 'node:path'
import { pathToFileURL } from 'node:url'

export async function withScratchPostgres(exercise) {
  const storeUrl = pathToFileURL(resolve('dist/storage/postgres-store.js'))
  const { PostgresStore } = await import(storeUrl.href)
  const root = mkdtempSync('/tmp/sidecar-37-')
  const data = root + '/data'
  const env = { PATH: process.env.PATH, LD_LIBRARY_PATH: process.env.LD_LIBRARY_PATH }
  const run = (bin, ...args) => execFileSync(bin, args, { env, encoding: 'utf8' }).trim()
  const ctl = (...args) => run('pg_ctl', '-D', data, '-w', ...args)
  const sql = (db, ...args) => run('psql', '-XqAtw', '-v', 'ON_ERROR_STOP=1',
    '-h', root, '-p', '5432', '-U', 'fixture', '-d', db, ...args)

  function cleanup() {
    if (existsSync(data + '/postmaster.pid')) ctl('stop', '-m', 'fast')
    rmSync(root, { recursive: true, force: true })
    assert.ok(!existsSync(root))
  }
  const interrupt = () => process.exit(130)
  const terminate = () => process.exit(143)
  process.once('exit', cleanup)
  process.once('SIGINT', interrupt)
  process.once('SIGTERM', terminate)
  try {
    run('initdb', '-D', data, '-U', 'fixture', '--auth-local=trust', '--auth-host=reject',
      '--no-locale', '-E', 'UTF8')
    appendFileSync(data + '/postgresql.conf', `
listen_addresses = ''
unix_socket_directories = '${root}'
port = 5432
`)
    ctl('start', '-l', root + '/server.log')
    assert.equal(sql('postgres', '-c', 'SHOW listen_addresses'), '')
    assert.equal(sql('postgres', '-c', 'SHOW unix_socket_directories'), root)

    // Exercise the shipped DDL separately. The adapter must initialize an empty DB.
    sql('postgres', '-c', 'CREATE DATABASE ddlcheck')
    sql('ddlcheck', '-f', 'integrations/sql/postgres-supabase-schema.sql')
    const result = sql('ddlcheck', '-c', `
      INSERT INTO sync_orders (tenant_id,id,numero,total,raw_json)
        VALUES ('demo',3,'O3',100,'{}');
      INSERT INTO sync_payments (tenant_id,id,provider,status,transaction_amount,raw_json)
        VALUES ('demo','Q','bacen-pix','approved',100,'{}');
      SELECT reconciliation_status FROM vw_payment_reconciliation;
      UPDATE sync_payments SET external_reference = 'O3' WHERE id = 'Q';
      SELECT reconciliation_status, payment_id FROM vw_payment_reconciliation;
    `)
    assert.equal(result, 'UNPAID_IN_GATEWAY\nMATCHED_PAID|Q')
    console.log('DDL passed. Q joined O3 only after the reference arrived.')

    const connectionString = 'postgresql:///postgres?user=fixture&port=5432&sslmode=disable&host='
      + encodeURIComponent(root)
    await exercise(new PostgresStore({ connectionString, maxPoolSize: 1 }))

    // Confirm what the adapter wrote using a separate SQL client.
    const stored = sql('postgres', '-c', `
      SELECT tenant_id, id, status, external_reference FROM sync_payments
      WHERE id IN ('P','Q') ORDER BY tenant_id, id
    `)
    assert.equal(stored, 'demo|P|charged_back|\ndemo|Q|approved|O3\nother-tenant|P|approved|O3')
  } finally {
    process.off('SIGINT', interrupt)
    process.off('SIGTERM', terminate)
    process.off('exit', cleanup)
    cleanup()
  }
}
