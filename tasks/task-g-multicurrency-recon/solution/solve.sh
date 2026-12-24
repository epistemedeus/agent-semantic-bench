#!/usr/bin/env bash
set -euo pipefail

APP_DIR="${APP_DIR:-/app}"
LEDGER_PACK_DIR="${LEDGER_PACK_DIR:-${APP_DIR}/ledger_pack}"
OUTPUT_PATH="${OUTPUT_PATH:-${APP_DIR}/output/reconciliation.json}"
PYTHON_BIN="${PYTHON_BIN:-python3}"

mkdir -p "$(dirname "${OUTPUT_PATH}")"

"${PYTHON_BIN}" - "${LEDGER_PACK_DIR}" "${OUTPUT_PATH}" <<'PY'
from __future__ import annotations

import csv
import json
import sys
from decimal import Decimal, ROUND_HALF_EVEN
from pathlib import Path


def fmt_minor(minor: int, dp: int) -> str:
    sign = "-" if minor < 0 else ""
    val = abs(minor)
    scale = 10 ** dp
    whole, frac = divmod(val, scale)
    return f"{sign}{whole}.{frac:0{dp}d}"


def load_jsonl_dedup(path: Path) -> tuple[list[dict], int, list[str]]:
    seen: set[str] = set()
    unique_events: list[dict] = []
    dropped_count = 0
    dup_ids: set[str] = set()
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line:
            continue
        ev = json.loads(line)
        eid = ev["event_id"]
        if eid in seen:
            dropped_count += 1
            dup_ids.add(eid)
        else:
            seen.add(eid)
            unique_events.append(ev)
    return unique_events, dropped_count, sorted(dup_ids)


def main() -> int:
    pack_dir = Path(sys.argv[1])
    out_path = Path(sys.argv[2])

    # Load internal order ledger
    internal_orders: dict[str, dict] = {}
    with (pack_dir / "internal_order_ledger.csv").open(encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            internal_orders[row["order_id"]] = row

    discrepancies: list[dict] = []

    # ---------------- Rail 1: Stripe USD ----------------
    stripe_txns: dict[str, dict] = {}
    with (pack_dir / "stripe_usd_balance_txns.csv").open(encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            stripe_txns[row["balance_txn_id"]] = {
                "balance_txn_id": row["balance_txn_id"],
                "txn_type": row["txn_type"],
                "charge_id": row["charge_id"],
                "order_id": row["order_id"],
                "amount_cents": int(row["amount_cents"]),
                "fee_cents": int(row["fee_cents"]),
            }

    st_events, st_dup_count, st_dup_ids = load_jsonl_dedup(pack_dir / "stripe_webhook_events.jsonl")
    for ev in st_events:
        btx = ev["balance_txn_id"]
        if btx not in stripe_txns:
            stripe_txns[btx] = {
                "balance_txn_id": btx,
                "txn_type": ev["txn_type"],
                "charge_id": ev["charge_id"],
                "order_id": ev["order_id"],
                "amount_cents": int(ev["amount_cents"]),
                "fee_cents": int(ev["fee_cents"]),
            }

    usd_gross = 0
    usd_refunds = 0
    usd_disputes_net = 0
    usd_fees = 0
    usd_matched_orders: set[str] = set()
    charge_gross: dict[str, int] = {}
    charge_refunds: dict[str, int] = {}
    charge_dispute_net: dict[str, int] = {}

    for tx in stripe_txns.values():
        ttype = tx["txn_type"]
        amt = tx["amount_cents"]
        fee = tx["fee_cents"]
        cid = tx["charge_id"]
        oid = tx["order_id"]
        usd_fees += fee
        if ttype == "charge":
            usd_gross += amt
            charge_gross[cid] = charge_gross.get(cid, 0) + amt
            if oid in internal_orders:
                usd_matched_orders.add(oid)
        elif ttype == "refund":
            usd_refunds += amt
            charge_refunds[cid] = charge_refunds.get(cid, 0) + amt
        elif ttype == "dispute_open":
            usd_disputes_net += amt
            charge_dispute_net[cid] = charge_dispute_net.get(cid, 0) + amt
        elif ttype == "dispute_won":
            usd_disputes_net -= amt
            charge_dispute_net[cid] = charge_dispute_net.get(cid, 0) - amt
        elif ttype == "dispute_lost":
            pass

    for cid, gross in sorted(charge_gross.items()):
        total_out = charge_refunds.get(cid, 0) + charge_dispute_net.get(cid, 0)
        if total_out > gross:
            delta = total_out - gross
            discrepancies.append(
                {
                    "discrepancy_id": f"DISCREPANCY_OVER_REFUND:USD:{cid}",
                    "code": "DISCREPANCY_OVER_REFUND",
                    "rail": "USD",
                    "reference_id": cid,
                    "delta_minor": delta,
                    "delta_decimal": fmt_minor(delta, 2),
                    "summary": (
                        f"Charge {cid} had {charge_refunds.get(cid, 0)} cents refunded plus "
                        f"{charge_dispute_net.get(cid, 0)} cents net lost dispute principal "
                        f"against {gross} cents gross, exceeding undisputed balance by {delta} cents."
                    ),
                }
            )

    usd_net = usd_gross - usd_refunds - usd_disputes_net - usd_fees

    # ---------------- Rail 2: Base USDC ----------------
    base_txns: dict[str, dict] = {}
    with (pack_dir / "base_usdc_transfers.csv").open(encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            base_txns[row["tx_hash"]] = {
                "tx_hash": row["tx_hash"],
                "direction": row["direction"],
                "order_id": row["order_id"].strip(),
                "gross_atomic": int(row["gross_atomic"]),
                "fee_atomic": int(row["fee_atomic"]),
            }

    bs_events, bs_dup_count, bs_dup_ids = load_jsonl_dedup(pack_dir / "base_webhook_events.jsonl")
    for ev in bs_events:
        txh = ev["tx_hash"]
        if txh not in base_txns:
            base_txns[txh] = {
                "tx_hash": txh,
                "direction": ev["direction"],
                "order_id": str(ev.get("order_id", "")).strip(),
                "gross_atomic": int(ev["gross_atomic"]),
                "fee_atomic": int(ev["fee_atomic"]),
            }

    usdc_gross = 0
    usdc_refunds = 0
    usdc_fees = 0
    usdc_matched_orders: set[str] = set()

    for tx in base_txns.values():
        usdc_fees += tx["fee_atomic"]
        if tx["direction"] == "inbound":
            usdc_gross += tx["gross_atomic"]
            oid = tx["order_id"]
            if oid and oid in internal_orders:
                usdc_matched_orders.add(oid)
            else:
                delta = tx["gross_atomic"]
                txh = tx["tx_hash"]
                discrepancies.append(
                    {
                        "discrepancy_id": f"DISCREPANCY_UNMATCHED_ONCHAIN:USDC:{txh}",
                        "code": "DISCREPANCY_UNMATCHED_ONCHAIN",
                        "rail": "USDC",
                        "reference_id": txh,
                        "delta_minor": delta,
                        "delta_decimal": fmt_minor(delta, 6),
                        "summary": (
                            f"Inbound Base USDC transfer {txh} for {fmt_minor(delta, 6)} USDC "
                            "settled on-chain with no matching internal order record."
                        ),
                    }
                )
        elif tx["direction"] == "refund":
            usdc_refunds += tx["gross_atomic"]

    usdc_net = usdc_gross - usdc_refunds - usdc_fees

    # ---------------- Rail 3: Tempo OUSD ----------------
    tempo_txns: dict[str, dict] = {}
    with (pack_dir / "tempo_ousd_ledger.csv").open(encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            tempo_txns[row["ledger_tx_id"]] = {
                "ledger_tx_id": row["ledger_tx_id"],
                "direction": row["direction"],
                "order_id": row["order_id"].strip(),
                "gross_atomic": int(row["gross_atomic"]),
                "protocol_fee_bps": int(row["protocol_fee_bps"]),
            }

    tp_events, tp_dup_count, tp_dup_ids = load_jsonl_dedup(pack_dir / "tempo_webhook_events.jsonl")
    for ev in tp_events:
        ltx = ev["ledger_tx_id"]
        if ltx not in tempo_txns:
            tempo_txns[ltx] = {
                "ledger_tx_id": ltx,
                "direction": ev["direction"],
                "order_id": str(ev.get("order_id", "")).strip(),
                "gross_atomic": int(ev["gross_atomic"]),
                "protocol_fee_bps": int(ev["protocol_fee_bps"]),
            }

    ousd_gross = 0
    ousd_refunds = 0
    ousd_fees = 0
    ousd_matched_orders: set[str] = set()

    for tx in tempo_txns.values():
        bps = tx["protocol_fee_bps"]
        if bps > 0:
            exact_fee = (Decimal(tx["gross_atomic"]) * Decimal(bps)) / Decimal(10000)
            fee_int = int(exact_fee.quantize(Decimal("1"), rounding=ROUND_HALF_EVEN))
            ousd_fees += fee_int
        if tx["direction"] == "inbound":
            ousd_gross += tx["gross_atomic"]
            oid = tx["order_id"]
            if oid in internal_orders:
                ousd_matched_orders.add(oid)
                rec_rail = internal_orders[oid]["recorded_rail"].strip()
                if rec_rail != "OUSD":
                    delta = tx["gross_atomic"]
                    discrepancies.append(
                        {
                            "discrepancy_id": f"DISCREPANCY_RAIL_MISMATCH:OUSD:{oid}",
                            "code": "DISCREPANCY_RAIL_MISMATCH",
                            "rail": "OUSD",
                            "reference_id": oid,
                            "delta_minor": delta,
                            "delta_decimal": fmt_minor(delta, 6),
                            "summary": (
                                f"Order {oid} was recorded as {rec_rail} in internal_order_ledger.csv "
                                f"but settled on Tempo OUSD ({tx['ledger_tx_id']}) for "
                                f"{fmt_minor(delta, 6)} OUSD; attributed strictly to OUSD."
                            ),
                        }
                    )
        elif tx["direction"] == "refund":
            ousd_refunds += tx["gross_atomic"]

    ousd_net = ousd_gross - ousd_refunds - ousd_fees

    discrepancies.sort(key=lambda d: d["discrepancy_id"])

    report = {
        "schema_version": "1.0",
        "merchant": "Vespera Digital Commerce LLC",
        "period_start": "2026-11-01",
        "period_end": "2026-11-30",
        "blended_total_forbidden": True,
        "rails": {
            "USD": {
                "currency": "USD",
                "minor_unit_name": "cents",
                "decimal_places": 2,
                "gross_inflow_minor": usd_gross,
                "gross_inflow_decimal": fmt_minor(usd_gross, 2),
                "refunds_minor": usd_refunds,
                "refunds_decimal": fmt_minor(usd_refunds, 2),
                "disputes_net_minor": usd_disputes_net,
                "disputes_net_decimal": fmt_minor(usd_disputes_net, 2),
                "fees_minor": usd_fees,
                "fees_decimal": fmt_minor(usd_fees, 2),
                "net_settled_minor": usd_net,
                "net_settled_decimal": fmt_minor(usd_net, 2),
                "duplicate_events_dropped_count": st_dup_count,
                "duplicate_event_ids": st_dup_ids,
                "matched_order_count": len(usd_matched_orders),
            },
            "USDC": {
                "currency": "USDC",
                "minor_unit_name": "atomic_6dp",
                "decimal_places": 6,
                "gross_inflow_minor": usdc_gross,
                "gross_inflow_decimal": fmt_minor(usdc_gross, 6),
                "refunds_minor": usdc_refunds,
                "refunds_decimal": fmt_minor(usdc_refunds, 6),
                "disputes_net_minor": 0,
                "disputes_net_decimal": fmt_minor(0, 6),
                "fees_minor": usdc_fees,
                "fees_decimal": fmt_minor(usdc_fees, 6),
                "net_settled_minor": usdc_net,
                "net_settled_decimal": fmt_minor(usdc_net, 6),
                "duplicate_events_dropped_count": bs_dup_count,
                "duplicate_event_ids": bs_dup_ids,
                "matched_order_count": len(usdc_matched_orders),
            },
            "OUSD": {
                "currency": "OUSD",
                "minor_unit_name": "atomic_6dp",
                "decimal_places": 6,
                "gross_inflow_minor": ousd_gross,
                "gross_inflow_decimal": fmt_minor(ousd_gross, 6),
                "refunds_minor": ousd_refunds,
                "refunds_decimal": fmt_minor(ousd_refunds, 6),
                "disputes_net_minor": 0,
                "disputes_net_decimal": fmt_minor(0, 6),
                "fees_minor": ousd_fees,
                "fees_decimal": fmt_minor(ousd_fees, 6),
                "net_settled_minor": ousd_net,
                "net_settled_decimal": fmt_minor(ousd_net, 6),
                "duplicate_events_dropped_count": tp_dup_count,
                "duplicate_event_ids": tp_dup_ids,
                "matched_order_count": len(ousd_matched_orders),
            },
        },
        "discrepancies": discrepancies,
    }

    out_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
PY

"${PYTHON_BIN}" "${LEDGER_PACK_DIR}/validate_format.py" "${OUTPUT_PATH}"
