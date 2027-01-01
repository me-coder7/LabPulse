# Changelog

All notable changes to LabPulse are documented in this file using date-stamped entries.

## 2027-01-01 (Free HF Gradio Space Entrypoint & Tracked Dist Bundle)

- Added root `app.py` (`25` lines) calling `ensure_artifacts(build_bm25=True)` and launching `uvicorn.run("src.api.main:app", host="0.0.0.0", port=int(os.environ.get("PORT", "7860")))` so free Hugging Face Gradio SDK Spaces serve the React + FastAPI app directly on port `7860`.
- Removed `frontend/dist/` from `.gitignore` (keeping `frontend/node_modules/` ignored) and tracked the built Vite bundle (`~295 KB`) so Python-only Spaces require zero Node.js build steps.
- Prepended `--extra-index-url https://download.pytorch.org/whl/cpu` to `requirements.txt` for automatic CPU-only PyTorch wheel installation on HF Spaces.

## 2027-01-01 (React + Tailwind Frontend, FastAPI SPA Serving & 2-Stage Dockerfile)

- Built editorial light-mode **React + TypeScript + Vite + Tailwind CSS (`@tailwindcss/vite`) + `lucide-react`** frontend under `frontend/src/`:
  - `HeaderBar` with live `/api/health` corpus trust pill (`Faculty · Papers · Active Grants`), `Shortlist (N)` drawer trigger, and `Data & Model Transparency` modal trigger.
  - `SearchComposer` with clickable sample-profile pills, segmented Region (`All`/`US`/`EU`/`India`), Paper Recency dropdown, `Verified Grants Only` toggle switch, skeleton loading cards, and crisp `FitCard` layout (micro-bars with non-US out-of-scope note instead of a zero bar, emerald grant pills, DOI paper links + matched keyword chips, client-side Shortlist drawer with CSV/Markdown export, 1-click Outreach Hook copy, and inline `Not Relevant` feedback pills).
- Updated `src/api/main.py` (`231` lines) with `CORSMiddleware` for Vite dev (`localhost:5173`) and `_attach_frontend()` serving `frontend/dist/` assets and SPA fallback while isolating `/api/*` 404s; added unit test coverage in `tests/test_api.py` (`30 passed` in `pytest -v`).
- Replaced `Dockerfile` with a 2-stage build (`node:20-slim` compiling `frontend/dist/` -> `python:3.13-slim` installing PyPI + `--extra-index-url https://download.pytorch.org/whl/cpu` and launching `uvicorn src.api.main:app --host 0.0.0.0 --port 7860`); added `frontend/node_modules/` and `frontend/dist/` to `.gitignore` and created `.dockerignore`. Kept `app/streamlit_app.py` untouched as an optional fallback.

## 2027-01-01 (Persistent Telemetry Backup, Audit CLI & Dockerfile Hardening)

- Added persistent Hugging Face Dataset JSONL backup & startup restore in `src/api/telemetry.py` (`restore_telemetry_backup()` hooked into `LabPulseEngine.__init__` in `src/api/main.py`): when `HF_TELEMETRY_REPO` + `HF_TOKEN` are set, events append locally to `data/telemetry_events.jsonl` (gitignored via `data/*.jsonl`), upload in background daemon threads via `HfApi().upload_file(...)`, pull/re-hydrate across container restarts, and isolate sync failures silently.
- Implemented `scripts/audit_telemetry.py` (`WF-04`) to report anonymized sessions, queries, p50/p95 latency, Precision@5 proxy, and reject-reason counts/percentages from SQLite or `telemetry_events.jsonl` (with `--pull-hf` and `--export` to `docs/TELEMETRY_AUDIT.md`).
- Hardened `Dockerfile` (UID `1000` non-root `user` owning `/app/data`, `--default-timeout=60 --extra-index-url https://download.pytorch.org/whl/cpu`), pinned `huggingface-hub==0.36.2` in `requirements.txt`, and verified full Linux `manylinux` + Python `3.13` wheel resolution (`torch-2.16.0+cpu`, `httpx2-2.18.4`, etc.).
- Added offline tests in `tests/test_api.py` and `tests/test_telemetry_audit.py` (`pytest -v`: `29 passed`).

## 2027-01-01 (Phase 3 — FastAPI Telemetry, Streamlit UI & Deployment Prep)

- Updated `src/retrieval/hybrid.py` (`normalize_title()`, `_dedup_track_scores()`, `_select_top_unique_papers()`) to deduplicate overlapping papers by normalized title before top-2 mean aggregation and top-3 Fit Card display, retaining the newest `pub_year` (then highest RRF score), with unit test coverage in `tests/test_retrieval.py`.
- Implemented `src/api/telemetry.py` and `src/api/main.py` (`LabPulseEngine`, `GET /api/health`, `POST /api/match`, `POST /api/feedback` supporting `shortlist`, `copy_hook`, `not_relevant` + 5 reject reasons including `Wrong Affiliation`), plus deterministic 2-sentence `build_outreach_hook()` and offline `TestClient` tests in `tests/test_api.py` (pinned `httpx2==2.18.4` in `requirements.txt`).
- Built editorial Streamlit UI in `app/streamlit_app.py` with 3 sample research queries, Region / Paper Recency / `Verified Active Grant Only` filters, Auditable Fit Cards (score bars, OpenAlex DOI links, matched keywords, grant/out-of-scope badges, 1-click feedback + copyable outreach hooks), and expandable `Model & Data Limitations (FR-12)` drawer.
- Updated `scripts/download_artifacts.py` (`HF_DATASET_REPO` / `LABPULSE_HF_REPO_ID` + `--build-bm25`) and added Hugging Face Spaces `Dockerfile` (port `7860`).
- Verified `pytest -v` (`26 passed`), live `/api/health` HTTP `200`, `AppTest` sample-query execution (`694.15 ms`), and live headless Streamlit server health check.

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
