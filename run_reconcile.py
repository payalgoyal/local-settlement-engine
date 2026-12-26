from __future__ import annotations

import argparse
from pathlib import Path

from src.audit_db import AuditDB, compute_batch_hash
from src.contracts import load_rules
import pandas as pd
from src.contracts import load_rules, validate_and_quarantine
from src.matcher import reconcile_ledgers
import json

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run ledger reconciliation.")
    parser.add_argument("--orders", required=True, help="Path to orders CSV")
    parser.add_argument("--payouts", required=True, help="Path to payouts CSV")
    parser.add_argument("--rules", default="config/rules.json", help="Path to rules JSON")
    parser.add_argument("--db", default="data/reconcile_audit.db", help="Path to SQLite audit DB")
    parser.add_argument("--out-dir", default="output", help="Directory for CSV/JSON reports")
    parser.add_argument("--force", action="store_true", help="Re-run even if batch_hash exists")
    return parser.parse_args()

def main() -> None:
    args = parse_args()
    rules = load_rules(args.rules)
    tolerance = float(rules.get("tolerance", 1.0))

    batch_hash = compute_batch_hash(args.orders, args.payouts, args.rules, tolerance)
    db = AuditDB(args.db)

    if db.already_processed(batch_hash) and not args.force:
        print(f"SKIPPED: batch already processed (hash={batch_hash[:12]}). Use --force to re-run.")
        return

    date_formats = rules.get("date_formats", ["%Y-%m-%d"])
    txn_aliases = rules.get("txn_type_aliases", {"settlement": "order"})

    orders_raw = pd.read_csv(args.orders)
    payouts_raw = pd.read_csv(args.payouts)

    orders_res = validate_and_quarantine(
        orders_raw,
        date_col="order_date",
        amount_cols=["gross_amount", "expected_payout"],
        date_formats=date_formats,
        source_name=Path(args.orders).name,
    )
    payouts_res = validate_and_quarantine(
        payouts_raw,
        date_col="settlement_date",
        amount_cols=["actual_payout"],
        date_formats=date_formats,
        source_name=Path(args.payouts).name,
    )

    payouts_clean = normalize_txn_types(payouts_res.clean_df, txn_aliases)
    match_res = reconcile_ledgers(orders_res.clean_df, payouts_clean, tolerance=tolerance)

    counts = {
        "matched": len(match_res.matched_df),
        "variance": len(match_res.variance_df),
        "unmatched_orders": len(match_res.unmatched_orders_df),
        "unmatched_payouts": len(match_res.unmatched_payouts_df),
        "duplicates": len(match_res.duplicate_flags_df),
        "quarantine": len(orders_res.quarantine_df) + len(payouts_res.quarantine_df),
    }

    exceptions_by_bucket = {
        "quarantine_orders": orders_res.quarantine_df,
        "quarantine_payouts": payouts_res.quarantine_df,
        "variance": match_res.variance_df,
        "unmatched_orders": match_res.unmatched_orders_df,
        "unmatched_payouts": match_res.unmatched_payouts_df,
        "duplicates": match_res.duplicate_flags_df,
    }

    print("COUNTS:", counts)

    meta = {
        "orders_file": str(args.orders),
        "payouts_file": str(args.payouts),
        "rules_file": str(args.rules),
        "force": bool(args.force),
    }
    run_id = db.record_run(
        batch_hash=batch_hash,
        tolerance=tolerance,
        counts=counts,
        exceptions_by_bucket=exceptions_by_bucket,
        meta=meta,
    )

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    for bucket, df in exceptions_by_bucket.items():
        if df is not None and not df.empty:
            df.to_csv(out_dir / f"{bucket}.csv", index=False)

    summary = {
        "run_id": run_id,
        "batch_hash": batch_hash,
        "tolerance": tolerance,
        "counts": counts,
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")

    print(f"DONE: run_id={run_id} saved to {args.db}, reports in {out_dir}")

def normalize_txn_types(df: pd.DataFrame, aliases: dict[str, str]) -> pd.DataFrame:
    out = df.copy()
    if "txn_type" not in out.columns:
        return out
    normalized_aliases = {
        str(k).strip().lower(): str(v).strip().lower()
        for k, v in aliases.items()
    }
    out["txn_type"] = (
        out["txn_type"]
        .astype(str)
        .str.strip()
        .str.lower()
        .replace(normalized_aliases)
    )
    return out

if __name__ == "__main__":
    main()