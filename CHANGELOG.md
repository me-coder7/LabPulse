# Changelog

All notable changes to LabPulse are documented in this file using date-stamped entries.

## 2026-12-31 (Phase 2 Complete — Tag `v0.2-eval`)

- Verified `allenai/specter2` (`Stack[proximity]`, cosine `0.959859` vs base; `1.000000` alignment check across Colab rows) and `allenai/specter2_adhoc_query` (`Stack[adhoc_query]`) activation.
- Synced all `45,422` Colab-encoded embeddings (`[45422, 768]` `float32`, `data/embeddings.npy`) into `data/labpulse.db` (`papers.embedding_row_idx`) and built `data/bm25.pkl`.
- Ran `python eval/run_benchmark.py --smoke-live` across all `4,958` professors (`3` CS/AI student queries): measured **`p50 = 272.90 ms`** and **`p95 = 355.87 ms`** end-to-end latency (`N = 23` unit tests passing in `pytest -v`).

## 2026-12-31 (Phase 2B — Offline Eval Gate & JSONL/Artifact Hardening)

- Implemented `eval/run_benchmark.py` and `tests/test_eval.py` against `niharshah/goldstandard-reviewer-paper-match` (`d_20_1`, `58` reviewers, `463` queries, `1,653` untied pairs) and logged reproducible metrics to `eval/results.json`: `hybrid_rrf` achieved `0.3342` overall error (`297.28 ms` p95), outperforming `bm25_only` (`0.3479`) and `specter2_only` (`0.3382`).
- Hardened `_load_records()` in `src/retrieval/encode_corpus.py` to iterate line-by-line (preserving literal `\u2028`/`\u2029` in abstracts) and report exact line numbers on `JSONDecodeError`, with regression tests in `tests/test_retrieval.py`.
- Added deployment artifact helper `scripts/download_artifacts.py` (`LABPULSE_HF_REPO_ID` / direct URL overrides).

## 2026-12-31 (Phase 2A — Hybrid Retrieval & Transparent Scoring)

- Verified `torch==2.16.0+cpu`, `transformers==4.57.6`, and `adapters==1.3.0` on Python 3.13.7 and pinned them in `requirements.txt`.
- Implemented `src/retrieval/encode_corpus.py` (`--export-jsonl`, CUDA/CPU `--encode`, `--sync-db`) and `src/retrieval/encoder.py` using `allenai/specter2_base` + `allenai/specter2` (proximity adapter) and `allenai/specter2_adhoc_query` (measured `31.3 ms` warm CPU query latency).
- Implemented `src/retrieval/hybrid.py` (`BM25Okapi` index cached to `data/bm25.pkl`, top-150 cosine + lexical tracks, max + padded top-2 mean aggregation, RRF `k = 60`, top-3 paper + keyword evidence) and `src/ranking/scorer.py` (`log1p` normalization, US `0.55/0.25/0.20` and non-US `0.73/0.27` re-normalized weights, region & `grant_only` filters).
- Exported `45,422` papers to `data/raw/papers_to_encode.jsonl` for Colab T4 GPU encoding and verified `N = 20` offline unit tests (`tests/test_retrieval.py`, `tests/test_scoring.py`, `pytest -v`).

## 2026-12-31 (Phase 1 Complete — Tag `v0.1-etl`)

- Resumed OpenAlex ingestion across all `50` seed universities (`30` US, `12` EU, `8` IN), populating `4,958` active CS/AI professors (`2,959` `US_FEDERAL_CHECKED`, `1,999` `OUT_OF_SCOPE`) and `45,422` unique papers (`100.0%` valid DOIs, `0` empty abstracts).
- Re-ran `src/etl/compute_velocity.py --no-backfill` across `39,031` 24-month works (`3,497` nonzero velocity PIs, `mean = 3.05`, `max = 27`, `1,026` single-author works skipped, `59` alphabetical-order PIs flagged).
- Completed NSF Awards + NIH RePORTER v2 active grant matching across all `2,959` US faculty (`896` active grants: `777` NSF, `119` NIH across `587` PIs; `max_us_grant_runway_months = 84.01`), added en-dash normalization in `src/etl/fuzzy_match.py`, and pruned rollover-expired grants in `src/etl/fetch_grants.py`.
- Validated full relational and scope integrity via `src/etl/validate_db.py`, confirming `phase_1_gate_met: true` in `data/etl_report.json` with `N = 13` unit tests passing (`pytest -v`).

## 2026-12-30 (Phase 1B/1C — Velocity & NSF/NIH Grant Join)

- Implemented `src/etl/compute_velocity.py` (`FR-04`, `WF-01` Step 2) to count unique 24-month junior first-authors where the PI is last author, skip single-author works (`123` skipped), and flag suspected alphabetical-order theory PIs (`12` flagged).
- Upgraded `src/etl/openalex_client.py` with thread-local sessions and `OpenAlexRateLimitError` fail-fast on daily budget limits, and batched `/works` queries (`10` authors/call) in `src/etl/fetch_openalex.py`.
- Implemented `src/etl/fuzzy_match.py`, `src/etl/fetch_grants.py`, and `src/etl/validate_db.py`, matching `183` active federal grants (`167` NSF, `16` NIH) across `138` of the `763` currently ingested US professors (`8` universities, `8,050` papers, `100.0%` valid DOIs) and exporting `data/etl_report.json` (`phase_1_gate_met: false` pending remaining `43` universities after OpenAlex daily quota reset / API key).
- Added offline unit tests in `tests/test_velocity.py` and `tests/test_grants_and_validation.py` (`N = 13` tests passing).

## 2026-12-30 (Day 2 — Phase 1A: OpenAlex ETL)

- Added `.env.example`, lightweight OpenAlex polite-pool REST client (`src/etl/openalex_client.py`) with `429`/`5xx` exponential backoff and `reconstruct_abstract()`.
- Implemented OpenAlex university resolution, CS/AI faculty filtering, 36-month DOI/abstract work ingestion, SQLite upserts, and resumable checkpointing in `src/etl/fetch_openalex.py`.
- Added offline mocked unit tests in `tests/test_openalex_etl.py` (`N = 8` total tests passing) and ran a live 3-university smoke test (`45` professors, `566` unique recent papers across MIT, Stanford, and CMU).
- Exported [`docs/LabPulse_SRS.pdf`](docs/LabPulse_SRS.pdf) containing the Master SRS and system architecture/SDLC workflow diagrams.

## 2026-12-30 (Day 1 — Phase 0)

- Initialized Phase 0 repository scaffold (`data/`, `src/`, `app/`, `eval/`, `tests/`, `scripts/`), normalized specification documents under `docs/`, and configured `.gitignore` and pinned `requirements.txt`.
- Populated `data/seed_universities.json` with 50 real CS/AI research universities across the US (`30`), Europe (`12`), and India (`8`).
- Implemented idempotent SQLite schema initialization in `src/db/schema.py` (`professors`, `papers`, `grants`, `query_logs`, `feedback_events` with `PRAGMA foreign_keys = ON`) and verified 5 passing unit tests in `tests/test_schema.py`.
