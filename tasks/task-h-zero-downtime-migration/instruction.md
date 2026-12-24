# Task: Fix Zero-Downtime Expand/Contract Migration Service

You are working inside `/app`, a multi-file Python standard-library SQLite and HTTP service (`mig_service/`) that performs zero-downtime expand-and-contract schema migrations from `accounts_v1` to `accounts_v2` while serving live concurrent HTTP traffic.

## Schema Transition

- Legacy table: `accounts_v1(id, email, balance_cents, status, updated_at, version)`
- Target table: `accounts_v2(id, email_normalized, balance_minor, currency, status, updated_at, version)`
- Migration phases: `v1` -> `expand` -> `backfill` -> `cutover`, with rollback back to `v1`.

## Observed Production Failures

The sequential smoke tests (`pytest -q tests/test_smoke.py`) pass on the starter code, but under realistic production traffic and repeated migration operations the service suffers severe data-loss and consistency bugs:

1. **Backfill clobbers newer concurrent writes and resurrects deletes**:
   Running `POST /migrate/backfill` while live traffic updates or deletes accounts overwrites newer dual-written rows in `accounts_v2` with stale snapshots from `accounts_v1` (lower `version`) and can resurrect rows deleted mid-backfill.
2. **Non-atomic dual-write split-brain and lost deletes**:
   During `expand` and `backfill`, writes to `accounts_v1` and `accounts_v2` are not atomic, secondary write errors are silently ignored, and `DELETE /accounts/<id>` fails to propagate across both tables.
3. **Rollback data loss after cutover**:
   Rolling back from `cutover` to `v1` (`POST /migrate/rollback`) drops inserts, updates, transfers, and deletes committed during `cutover`. Rollback must preserve 100% of committed mutations (exact row set, balances, emails, statuses, and versions) in `accounts_v1`, and re-running expand/backfill/cutover after a rollback must work cleanly.
4. **Non-idempotent DDL, missing constraint parity, and inconsistent email normalization**:
   Calling `POST /migrate/expand` or `POST /migrate/backfill` more than once fails or misbehaves; `accounts_v2` is missing database-level `UNIQUE(email_normalized)`, `CHECK(balance_minor >= 0)`, and `NOT NULL` constraints; and `email_normalized` (`email.strip().lower()`) is not normalized consistently across dual-write and backfill.
5. **SQLite lock contention and lost-update races on concurrent transfers**:
   Under concurrent `POST /accounts/transfer` requests and simultaneous backfill, the service throws `database is locked` errors (HTTP 500), loses balance updates, or allows negative balances.

## Requirements

- Fix all defects inside `/app/mig_service/` using only the Python standard library.
- Preserve the existing HTTP API contract and keep `tests/test_smoke.py` passing.
- Ensure `PRAGMA journal_mode=WAL`, `PRAGMA busy_timeout`, and `BEGIN IMMEDIATE` transactions are used so concurrent HTTP transfers and live backfill never fail with lock errors or lose money.
- Ensure `accounts_v2` enforces `UNIQUE(email_normalized)`, `CHECK(balance_minor >= 0)`, and `NOT NULL` constraints in SQLite itself.
- Ensure `GET /migrate/verify` accurately compares `accounts_v1` and `accounts_v2` row-by-row (count, normalized email, balance, status, version).
