from dataclasses import dataclass
import pandas as pd

@dataclass
class MatchResult:
    matched_df: pd.DataFrame
    variance_df: pd.DataFrame
    unmatched_orders_df: pd.DataFrame
    unmatched_payouts_df: pd.DataFrame
    duplicate_flags_df: pd.DataFrame

def _prepare_ledger_frame(
    df: pd.DataFrame,
    amount_col: str,
    txn_type_col: str = "txn_type",
    default_txn_type: str = "order",
) -> pd.DataFrame:
    work = df.copy()

    # 1. Clean join key (whitespace free)
    work["order_id"] = work["order_id"].astype(str).str.strip()

    # 2. Normalize transaction event type (forward order vs return/refund)
    if txn_type_col in work.columns:
        work["txn_type"] = (
            work[txn_type_col]
            .fillna(default_txn_type)
            .astype(str)
            .str.strip()
            .str.lower()
        )
    else:
        work["txn_type"] = default_txn_type

    # 3. Keep numeric value clean; signing rules can be applied upstream or here
    work["ledger_amount"] = pd.to_numeric(work[amount_col], errors="coerce")

    # 4. Event-level grain key (not just order_id, so reversals stay distinct)
    work["match_grain_key"] = (
        work["order_id"] + "|" + work["txn_type"] + "|" + work["ledger_amount"].round(2).astype(str)
    )
    return work

def _split_duplicates(
    df: pd.DataFrame,
    source_label: str,
    subset_cols: list[str] | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    cols = subset_cols or ["order_id", "txn_type", "ledger_amount"]

    # keep=False marks ALL copies of a repeated grain (not just the 2nd one)
    dup_mask = df.duplicated(subset=cols, keep=False)

    flagged = df.loc[dup_mask].copy()
    if not flagged.empty:
        flagged["source_side"] = source_label
        flagged["flag_reason"] = "duplicate_grain_entry"

    # Keep first occurrence for downstream matching so we don't double-count,
    # while preserving every repeated row in flagged for audit.
    deduped_for_match = df.drop_duplicates(subset=cols, keep="first").copy()
    return deduped_for_match, flagged

def reconcile_ledgers(
    orders_df: pd.DataFrame,
    payouts_df: pd.DataFrame,
    expected_col: str = "expected_payout",
    actual_col: str = "actual_payout",
    tolerance: float = 1.0,
) -> MatchResult:
    orders_prep = _prepare_ledger_frame(orders_df, amount_col=expected_col, default_txn_type="order")
    payouts_prep = _prepare_ledger_frame(payouts_df, amount_col=actual_col, default_txn_type="order")

    orders_match, orders_dups = _split_duplicates(orders_prep, source_label="orders")
    payouts_match, payouts_dups = _split_duplicates(payouts_prep, source_label="payouts")

    # Outer merge on order_id + txn_type so forward orders and returns pair within their own leg
    merged = pd.merge(
        orders_match,
        payouts_match,
        on=["order_id", "txn_type"],
        how="outer",
        suffixes=("_order", "_payout"),
        indicator=True,
    )

    unmatched_orders_df = merged.loc[merged["_merge"] == "left_only"].copy()
    unmatched_payouts_df = merged.loc[merged["_merge"] == "right_only"].copy()
    both_df = merged.loc[merged["_merge"] == "both"].copy()

    # Signed variance: positive means payout less than expected (shortfall)
    both_df["variance"] = both_df["ledger_amount_order"] - both_df["ledger_amount_payout"]
    both_df["abs_variance"] = both_df["variance"].abs()

    within_tol = both_df["abs_variance"] <= tolerance
    matched_df = both_df.loc[within_tol].copy()
    variance_df = both_df.loc[~within_tol].copy()

    duplicate_flags_df = pd.concat([orders_dups, payouts_dups], ignore_index=True)

    return MatchResult(
        matched_df=matched_df,
        variance_df=variance_df,
        unmatched_orders_df=unmatched_orders_df,
        unmatched_payouts_df=unmatched_payouts_df,
        duplicate_flags_df=duplicate_flags_df,
    )