# LabPulse

**Active Lab Funding & Method-Level Professor Matcher**

LabPulse helps MS, PhD, and research internship applicants discover active, methodologically aligned faculty labs—replacing broad keyword searches and hallucinated LLM recommendations with verifiable paper DOIs, active federal grant signals, and recent junior author influx.

## Problem Statement

Prospective research students face two structural failures when shortlisting advisors:

1. **Topic vs. Method Drift:** Broad topic overlap (e.g., "machine learning") misses exact methodological alignment across architectures, datasets, and experimental pipelines.
2. **Stale Hiring & Funding Signals:** Historical publication lists show past work rather than whether a lab currently holds active grant runway or is actively onboarding new first-authors.

## Architecture Overview

LabPulse is organized into three auditable layers (see [`docs/01_MASTER_SRS.md`](docs/01_MASTER_SRS.md) and [`docs/02_WORKFLOWS_AND_SDLC.md`](docs/02_WORKFLOWS_AND_SDLC.md)):

1. **Layer 1 — Ingestion & Entity Resolution (`src/etl/`)**
   - Ingests CS/AI faculty and 36-month works with reconstructed abstracts from OpenAlex across 50 seeded universities (`30 US`, `12 EU`, `8 IN` in `data/seed_universities.json`).
   - Joins active US federal awards from NSF Awards and NIH RePORTER v2 via fuzzy PI + institution matching (`>= 0.88`).
   - Computes `new_first_authors_24m` where the PI appears as last author.
2. **Layer 2 — Hybrid Retrieval & Transparent Scoring (`src/retrieval/`, `src/ranking/`)**
   - Combines dense scientific embeddings (`allenai/specter2` + `allenai/specter2_adhoc_query`) with `BM25` via Reciprocal Rank Fusion (`k = 60`).
   - Scores labs transparently across method fit (`0.55`), grant runway (`0.25`), and 24-month first-author influx (`0.20`), re-normalizing weights (`0.73` / `0.27`) for non-US professors outside NSF/NIH scope so international faculty are never penalized to zero.
3. **Layer 3 — Auditable Fit Cards & Telemetry (`src/api/`, `app/`)**
   - FastAPI backend and Streamlit UI surfacing verbatim OpenAlex DOI links, verified grant badges (or an explicit out-of-scope notice), and 1-click user feedback (`shortlist`, `copy_hook`, `not_relevant` + reason taxonomy).

### Current Status & Known Scope Boundaries (Phase 3 Complete — App & Deployment Ready)

- **Phase 0 (`v0.0-init`):** Repository scaffold, planning specs, 50-university seed dataset, and SQLite schema (`src/db/schema.py`) complete.
- **Phase 1 (`v0.1-etl`):** Populated `4,958` active CS/AI professors across `50` seeded universities (`2,959` US, `1,199` EU, `800` India), `45,422` unique 36-month papers (`100.0%` valid DOIs), 24-month author velocity (`mean = 3.05`, `max = 27`), and `896` active federal grants (`777` NSF, `119` NIH across `587` US faculty) — `phase_1_gate_met: true` in [`data/etl_report.json`](data/etl_report.json).
- **Phase 2 (`v0.2-eval` — Hybrid `SPECTER2` + `BM25` Retrieval & Offline Benchmark):**
  - Encoded all `45,422` papers into L2-normalized `[45422, 768]` `float32` vectors (`data/embeddings.npy`), synced `embedding_row_idx` in `data/labpulse.db`, and built `data/bm25.pkl`.
  - Offline benchmark on `niharshah/goldstandard-reviewer-paper-match` (`d_20_1`, `58` reviewers, `463` queries, `1,653` untied pairs; [`eval/results.json`](eval/results.json)): `hybrid_rrf` (`k = 60`) achieved **`0.3342`** overall pairwise error (`0.2238` easy `|diff| >= 2`, `0.3386` hard `|diff| == 1`), beating `bm25_only` (`0.3479`) and `specter2_only` (`0.3382`).
  - Live `4,958`-professor CPU smoke test (`3` queries) achieved **`p50 = 272.90 ms`** and **`p95 = 355.87 ms`** end-to-end latency.
- **Phase 3 (FastAPI Telemetry, Streamlit UI & HF Spaces Container):**
  - Deduplicated overlapping paper titles (e.g., arXiv + conference versions) in [`src/retrieval/hybrid.py`](src/retrieval/hybrid.py) before ranking and Fit Card rendering, preferring newest publication year.
  - Built FastAPI service ([`src/api/main.py`](src/api/main.py)) and telemetry store ([`src/api/telemetry.py`](src/api/telemetry.py)) exposing `GET /api/health`, `POST /api/match`, `POST /api/feedback`, and zero-LLM-cost `build_outreach_hook()`.
  - Built [`app/streamlit_app.py`](app/streamlit_app.py) with sample research profiles, Region / Paper Recency / `Verified Active Grant Only` filters, Auditable Fit Cards, 1-click feedback + outreach hooks, and an expandable **Model & Data Limitations** drawer.
  - Added Hugging Face Spaces [`Dockerfile`](Dockerfile) (port `7860`) and updated [`scripts/download_artifacts.py`](scripts/download_artifacts.py) (`HF_DATASET_REPO` + `--build-bm25`); `26/26` unit tests passing in `pytest -v`.
- **Documented Limitations:**
  - NSF Awards and NIH RePORTER cover US-affiliated principal investigators only. All `1,999` non-US professors across Europe and India are tagged `OUT_OF_SCOPE` for federal grant checks (`0` grants linked, `active_grant_runway_months IS NULL`) and scored on re-normalized method fit (`0.73`) + student influx (`0.27`) weights.
  - On exact `|diff| == 1` pairs (`N = 251`) in the offline benchmark, `bm25_only` (`0.3307`) slightly outperformed `hybrid_rrf` (`0.3386`), while `specter2_only` led on `0 < |diff| <= 1` (`0.3856`).

## Documentation

- [`docs/LabPulse_SRS.pdf`](docs/LabPulse_SRS.pdf) — Exported Master SRS with architecture and 14-day SDLC workflow diagrams
- [`docs/01_MASTER_SRS.md`](docs/01_MASTER_SRS.md) — Master Software Requirements Specification (`FR-01`–`FR-12`, `NFR-01`–`NFR-07`, SQLite schema)
- [`docs/02_WORKFLOWS_AND_SDLC.md`](docs/02_WORKFLOWS_AND_SDLC.md) — Mermaid diagrams, XML workflow contracts, 14-day SDLC, risk register
- [`docs/03_GITHUB_EOD_PLAYBOOK.md`](docs/03_GITHUB_EOD_PLAYBOOK.md) — Target repository structure and daily EOD GitHub workflow
- [`docs/04_ANTIGRAVITY_HANDOFF.md`](docs/04_ANTIGRAVITY_HANDOFF.md) — Engineering guardrails and phase prompts

## Setup (Windows PowerShell)

```powershell
# 1. Create and activate the virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Install pinned dependencies
pip install -r requirements.txt

# 3. Configure optional OpenAlex polite pool email
Copy-Item .env.example .env

# 4. Initialize the SQLite database schema (creates data/labpulse.db)
python -m src.db.schema

# 5. Ingest OpenAlex faculty & 36m works (resumable; use --limit-unis 3 for a fast smoke test)
python -m src.etl.fetch_openalex

# 6. Compute 24-month junior first-author velocity and match active NSF/NIH grants
python -m src.etl.compute_velocity
python -m src.etl.fetch_grants

# 7. Validate SQLite integrity and export data/etl_report.json
python -m src.etl.validate_db

# 8. Export corpus JSONL for Colab T4 GPU encoding, encode embeddings, and sync row indices
python -m src.retrieval.encode_corpus --export-jsonl
python -m src.retrieval.encode_corpus --encode
python -m src.retrieval.encode_corpus --sync-db

# 9. Run the unit test suite
pytest -v

# 10. Launch the Streamlit UI (in-process engine) or FastAPI backend
streamlit run app/streamlit_app.py
uvicorn src.api.main:app --host 0.0.0.0 --port 8000
```

## Hugging Face Spaces Deployment & Persistent Telemetry

[`Dockerfile`](Dockerfile) exposes port `7860`, configures a non-root UID `1000` user with write access to `/app/data`, installs CPU-only `torch` via `--extra-index-url https://download.pytorch.org/whl/cpu`, and runs `python scripts/download_artifacts.py --build-bm25 && streamlit run app/streamlit_app.py --server.port=7860 --server.address=0.0.0.0`.

- Set `HF_DATASET_REPO` (or `LABPULSE_DB_URL` / `LABPULSE_EMBEDDINGS_URL`) in Space settings so precomputed `labpulse.db` and `embeddings.npy` download at startup without storing large binaries in Git.
- Optionally set `HF_TELEMETRY_REPO` (private HF Dataset repo) and `HF_TOKEN` so `query_logs` and `feedback_events` append to `data/telemetry_events.jsonl`, sync to HF in non-blocking background threads, and re-hydrate on container restarts.
- Audit collected telemetry locally or from pulled JSONL logs via [`scripts/audit_telemetry.py`](scripts/audit_telemetry.py):

```powershell
python -m scripts.audit_telemetry --pull-hf --export
```
