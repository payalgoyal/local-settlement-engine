from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import json
import hashlib

import pandas as pd

@dataclass
class ContractResult:
    clean_df : pd.DataFrame
    quarantine_df : pd.DataFrame

def load_rules(rules_path : str | Path) -> dict:
    with Path(rules_path).open("r",encoding="utf-8") as f:
        return json.load(f)

def compute_sha256(file_path : str | Path) -> str:
    hasher = hashlib.sha256()
    with Path(file_path).open("rb") as f:
        for chunk in iter(lambda : f.read(8192),b""):
            hasher.update(chunk)
    return hasher.hexdigest()

def normalize_header(col: str) -> str:
    return col.strip().lower().replace("-","_").replace(" ","_")

def map_columns(
        df : pd.DataFrame,
        alias_map: dict[str, list[str]],
        required_columns: list[str],
        source_name: str,
    ) -> pd.DataFrame:
        normalized_lookup = {normalize_header(c): c for c in df.columns}
        rename_plan: dict[str, str] = {}

        for canonical_col, aliases in alias_map.items():
            for alias in aliases:
                norm_alias = normalize_header(alias)
                if norm_alias in normalized_lookup:
                    raw_col = normalized_lookup[norm_alias]
                    rename_plan[raw_col] = canonical_col
                    break
        mapped_df = df.rename(columns=rename_plan).copy()

        missing = [col for col in required_columns if col not in mapped_df.columns]
        if missing:
            raise ValueError(
                f"[{source_name}] Missing required columns after profile mapping: {missing}. "
                f"Found columns: {list(mapped_df.columns)}"
            )
        return mapped_df

def _parse_dates_with_formats(
    series: pd.Series,
    date_formats: list[str],
) -> pd.Series:
    parsed = pd.Series(pd.NaT, index=series.index, dtype="datetime64[ns]")

    for fmt in date_formats:
        mask = parsed.isna()
        if not mask.any():
            break
        attempt = pd.to_datetime(series[mask], format=fmt, errors="coerce")
        parsed.loc[mask] = attempt

    return parsed

def validate_and_quarantine(
    df: pd.DataFrame,
    date_col: str,
    amount_cols: list[str],
    date_formats: list[str],
    source_name: str,
) -> ContractResult:
    work = df.copy()
    reasons: list[list[str]] = [[] for _ in range(len(work))]

    # 1. ID check
    order_id = work["order_id"].astype(str).str.strip()
    missing_id_mask = work["order_id"].isna() | (order_id == "") | (order_id.str.lower() == "nan")
    for idx in work.index[missing_id_mask]:
        pos = work.index.get_loc(idx)
        reasons[pos].append("missing_order_id")

    # 2. Date parsing + check
    parsed_dates = _parse_dates_with_formats(work[date_col], date_formats)
    bad_date_mask = parsed_dates.isna()
    for idx in work.index[bad_date_mask]:
        pos = work.index.get_loc(idx)
        reasons[pos].append(f"invalid_{date_col}")
    work[date_col] = parsed_dates

    # 3. Numeric amount coercion + check
    for col in amount_cols:
        numeric_vals = pd.to_numeric(work[col], errors="coerce")
        bad_num_mask = numeric_vals.isna()
        for idx in work.index[bad_num_mask]:
            pos = work.index.get_loc(idx)
            reasons[pos].append(f"invalid_{col}")
        work[col] = numeric_vals

    # 4. Split clean vs quarantine
    reason_series = pd.Series([";".join(r) for r in reasons], index=work.index)
    quarantine_mask = reason_series != ""

    quarantine_df = work.loc[quarantine_mask].copy()
    quarantine_df["quarantine_reason"] = reason_series.loc[quarantine_mask]
    quarantine_df["source_file"] = source_name

    clean_df = work.loc[~quarantine_mask].copy()
    clean_df["order_id"] = order_id.loc[~quarantine_mask]

    return ContractResult(clean_df=clean_df, quarantine_df=quarantine_df)