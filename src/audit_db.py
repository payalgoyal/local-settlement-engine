from __future__ import annotations

import pandas as pd
import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

def compute_batch_hash(
    orders_path: str | Path,
    payouts_path: str | Path,
    rules_path: str | Path,
    tolerance: float,
) -> str:
    hasher = hashlib.sha256()

    for p in (orders_path, payouts_path, rules_path):
        data = Path(p).read_bytes()
        hasher.update(Path(p).name.encode("utf-8"))
        hasher.update(b"\x00")
        hasher.update(data)
        hasher.update(b"\x00")
    hasher.update(f"tolerance={tolerance}".encode("utf-8"))
    return hasher.hexdigest()

class AuditDB:
    def __init__(self, db_path: str | Path = "data/reconcile_audit.db") -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.db_path)

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS runs (
                    run_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    batch_hash TEXT NOT NULL UNIQUE,
                    created_at TEXT NOT NULL,
                    tolerance REAL NOT NULL,
                    matched_count INTEGER NOT NULL,
                    variance_count INTEGER NOT NULL,
                    unmatched_orders_count INTEGER NOT NULL,
                    unmatched_payouts_count INTEGER NOT NULL,
                    duplicate_count INTEGER NOT NULL,
                    quarantine_count INTEGER NOT NULL,
                    meta_json TEXT
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS exceptions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    batch_hash TEXT NOT NULL,
                    bucket TEXT NOT NULL,
                    order_id TEXT,
                    txn_type TEXT,
                    payload_json TEXT NOT NULL
                )
                """
            )

    def already_processed(self, batch_hash: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM runs WHERE batch_hash = ?", (batch_hash,)
            ).fetchone()
            return row is not None

    def record_run(
        self,
        batch_hash: str,
        tolerance: float,
        counts: dict[str, int],
        exceptions_by_bucket: dict[str, pd.DataFrame],
        meta: dict | None = None,
    ) -> int | None:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO runs (
                    batch_hash, created_at, tolerance,
                    matched_count, variance_count,
                    unmatched_orders_count, unmatched_payouts_count,
                    duplicate_count, quarantine_count, meta_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    batch_hash,
                    now,
                    tolerance,
                    counts.get("matched", 0),
                    counts.get("variance", 0),
                    counts.get("unmatched_orders", 0),
                    counts.get("unmatched_payouts", 0),
                    counts.get("duplicates", 0),
                    counts.get("quarantine", 0),
                    json.dumps(meta or {}),
                ),
            )

            rows_to_insert = []
            for bucket, df in exceptions_by_bucket.items():
                if df is None or df.empty:
                    continue
                for rec in df.to_dict(orient="records"):
                    order_id = str(rec.get("order_id", ""))
                    txn_type = str(rec.get("txn_type", ""))
                    rows_to_insert.append(
                        (batch_hash, bucket, order_id, txn_type, json.dumps(rec, default=str))
                    )

            if rows_to_insert:
                conn.executemany(
                    """
                    INSERT INTO exceptions (batch_hash, bucket, order_id, txn_type, payload_json)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    rows_to_insert,
                )

            row = conn.execute(
                "SELECT run_id FROM runs WHERE batch_hash = ?",
                (batch_hash,),
            ).fetchone()
            return int(row[0]) if row else None