# Changelog

All notable changes to LabPulse are documented in this file using date-stamped entries.

## 2026-12-30 (Day 2 — Phase 1A: OpenAlex ETL)

- Added `.env.example`, lightweight OpenAlex polite-pool REST client (`src/etl/openalex_client.py`) with `429`/`5xx` exponential backoff and `reconstruct_abstract()`.
- Implemented OpenAlex university resolution, CS/AI faculty filtering, 36-month DOI/abstract work ingestion, SQLite upserts, and resumable checkpointing in `src/etl/fetch_openalex.py`.
- Added offline mocked unit tests in `tests/test_openalex_etl.py` (`N = 8` total tests passing) and ran a live 3-university smoke test (`45` professors, `566` unique recent papers across MIT, Stanford, and CMU).
- Exported [`docs/LabPulse_SRS.pdf`](docs/LabPulse_SRS.pdf) containing the Master SRS and system architecture/SDLC workflow diagrams.

## 2026-12-30 (Day 1 — Phase 0)

- Initialized Phase 0 repository scaffold (`data/`, `src/`, `app/`, `eval/`, `tests/`, `scripts/`), normalized specification documents under `docs/`, and configured `.gitignore` and pinned `requirements.txt`.
- Populated `data/seed_universities.json` with 50 real CS/AI research universities across the US (`30`), Europe (`12`), and India (`8`).
- Implemented idempotent SQLite schema initialization in `src/db/schema.py` (`professors`, `papers`, `grants`, `query_logs`, `feedback_events` with `PRAGMA foreign_keys = ON`) and verified 5 passing unit tests in `tests/test_schema.py`.
