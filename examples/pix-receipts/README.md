# Does rejecting P for O3 accept Q for O3?

**No.** Leave Q open. In this invented example, P and Q are each BRL 100.
Each could cover O3 alone or O1 and O2 together. Equal totals give no reason
to choose. Only a later reference links Q to O3.

[asleugim](https://github.com/asleugim) opened [ERP Sidecar #37](https://github.com/asleugim/erp-sidecar/issues/37).
This independent example uses ERP Sidecar under its MIT license.
Copyright (c) 2026 ERP Sidecar Contributors. Pix is a trademark of Banco Central do Brasil.

## Run

Use Node 22.13 or newer. Run from a trusted checkout of
[asleugim/erp-sidecar at a59e658](https://github.com/asleugim/erp-sidecar/tree/a59e658e052caa132426bd7be05e798cd4b56a1a).
Keep the example outside the checkout. Replace the example path below.

```sh
git rev-parse HEAD
# a59e658e052caa132426bd7be05e798cd4b56a1a
npm ci --ignore-scripts --no-audit --no-fund
npm run build
node /path/to/unmatched.mjs
```

SQLite runs in memory with just `unmatched.mjs`. The test writes invented
rows and reads the built service and store. It makes no ERP or payment calls.
The open choices and the rejection exist only in this example.

## Check the five lines of JSON

O1 and O2 cost BRL 40 and BRL 60. R already names O4 for BRL 30.
`approvedCents` counts eligible receipts. `reportedCents` counts approved
payments linked to orders. The two totals answer different questions.

| Step | Expected result |
| --- | --- |
| Replay identical P | P appears once. P and Q each have both choices. Only R matches O4. |
| Reject P for O3 | P keeps O1 + O2. Q keeps both choices. The stored matches stay the same. |
| Add O3 to Q at BRL 100 | Q matches O3. Only P for O1 + O2 remains open. |
| Mark P charged back | No suggestion remains. The other tenant’s P stays approved. |
| Add S at BRL 99.99 | S appears with an empty list. It is one cent short. |

Expect `PASS` and exit code 0. Only current choices for the demo tenant in BRL
can receive a rejection. The fixture checks one day and uses exact cents.
Try changing `split` from `[40, 60]` to `[45, 55]`. It should still
pass. With `[40, 59.99]` the first assertion about the totals and choices should fail.

## Optional local PostgreSQL run

Place `postgres.mjs` beside the example. Use an unprivileged Unix account with
`initdb`, `pg_ctl`, `postgres` and `psql` on PATH. The tested version was 16.16.

```sh
node /path/to/unmatched.mjs --postgres
```

The helper starts a temporary cluster under `/tmp` with a private Unix socket
and no TCP listener. It takes no database address. It checks the shipped
PostgreSQL/Supabase SQL file in one database. Expect a DDL pass line first.
The real PostgreSQL adapter initializes a separate empty database and runs
the same case. The helper stops and removes the cluster on exit.
