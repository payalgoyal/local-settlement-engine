# Local Settlement Engine

Config-driven data reconciliation and validation pipeline for matching order records against settlement/payout files before downstream analytics.

## Overview
Acts as a lightweight **data quality gate** (Bronze-to-Silver boundary):
- Validates and maps inputs using profile-based rules (`config/rules.json`)
- Enforces contracts and matching logic (`src/contracts.py`, `src/matcher.py`)
- Tracks run history and prevents duplicate batch processing (`src/audit_db.py`)
- Outputs matched/exception artifacts for inspection or BI ingestion

## Project Structure
```text
Local_settlement_engine/
├── config/
│   └── rules.json
├── data/
│   ├── sample_orders.csv
│   └── sample_payouts.csv
├── src/
│   ├── audit_db.py
│   ├── contracts.py
│   └── matcher.py
├── tests/
│   ├── test_audit_db.py
│   └── test_rules_config.py
├── .gitignore
├── pyproject.toml
└── run_reconcile.py