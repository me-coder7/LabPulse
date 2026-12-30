# Changelog

All notable changes to LabPulse are documented in this file using date-stamped entries.

## 2026-12-30

- Initialized Phase 0 repository scaffold (`data/`, `src/`, `app/`, `eval/`, `tests/`, `scripts/`), normalized specification documents under `docs/`, and configured `.gitignore` and pinned `requirements.txt`.
- Populated `data/seed_universities.json` with 50 real CS/AI research universities across the US (`30`), Europe (`12`), and India (`8`).
- Implemented idempotent SQLite schema initialization in `src/db/schema.py` (`professors`, `papers`, `grants`, `query_logs`, `feedback_events` with `PRAGMA foreign_keys = ON`) and verified 5 passing unit tests in `tests/test_schema.py`.
